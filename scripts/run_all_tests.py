# -*- coding: utf-8 -*-
"""Прогон тестов проекта — все или только затронутые правкой.

Запуск (из корня проекта):
    python scripts/run_all_tests.py                  # все scripts/test_*.py
    python scripts/run_all_tests.py --changed         # только тесты, которых касаются правки в рабочей копии
    python scripts/run_all_tests.py battle --changed   # то же, но с фильтром по имени

Зачем отдельный раннер. Тесты печатают итог живым текстом с эмодзи и стрелками
(«… → …: OK»), а консоль Windows по умолчанию работает в cp1251: `→`, `×` и эмодзи
в неё не кодируются, и тест падал с UnicodeEncodeError уже ПОСЛЕ всех проверок —
ложный провал на ровном месте. Раннер принудительно включает UTF-8 и для себя,
и для каждого дочернего процесса, поэтому один и тот же набор честно показывает
реальные падения, а не кодировку.

Про --changed. Полный набор идёт минуты, а после мелкой правки нужно проверять
только её след. Раннер читает git-изменения, строит по импортам карту «модуль →
кто его использует» и берёт тесты, которые трогают изменённый модуль или его
прямых потребителей. Дальше одного шага не идём намеренно: за два шага цепочка
через `main` и `db` добирает почти весь набор, и экономии не остаётся. Если
выборка всё равно раздувается больше половины тестов, раннер честно гоняет всё;
а если на одном шаге тестов не нашлось вовсе (экран, до которого доходят только
через диспетчер) — расширяется по всей цепочке импортов, чтобы не отчитаться
«чисто» на пустой выборке.
Перед коммитом и перезапуском бота стоит прогнать полный набор: выборочный режим
экономит время в работе, но не заменяет финальную проверку.

Каждый тест — самостоятельный скрипт с sys.exit-кодом: он и есть источник правды.
"""
import ast
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TESTS_DIR = ROOT / "scripts"
PER_TEST_TIMEOUT = 300  # секунд; тест-долгожитель лучше поймать, чем ждать вечно
TAIL_LINES = 15  # сколько строк вывода показать у упавшего теста
SKIP_DIRS = {".git", "__pycache__", "backups", "data", "logs", ".pytest_cache", ".vkbottle"}


def _force_utf8_environment() -> None:
    """UTF-8 и для себя, и для дочерних процессов (Windows cp1251 иначе ломает print)."""
    os.environ["PYTHONUTF8"] = "1"
    os.environ["PYTHONIOENCODING"] = "utf-8"
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace")
        except (AttributeError, ValueError):
            pass


# ---------- выбор затронутых тестов ----------

def _project_modules() -> dict:
    """Карта «имя модуля → файл» по всему проекту, кроме самих тестов."""
    modules = {}
    for path in ROOT.rglob("*.py"):
        rel = path.relative_to(ROOT)
        if any(part in SKIP_DIRS for part in rel.parts[:-1]):
            continue
        if rel.parts and rel.parts[0] == "scripts":
            continue
        name = ".".join(rel.with_suffix("").parts)
        if name.endswith(".__init__"):
            name = name[:-len(".__init__")]
        modules[name] = path
    return modules


def _imported_modules(path: Path, known: set) -> set:
    """Какие известные проекту модули тянет файл (по верхнеуровневым import)."""
    try:
        tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
    except (SyntaxError, OSError):
        return set()
    found = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                found.add(alias.name)
        elif isinstance(node, ast.ImportFrom) and not node.level:
            base = node.module or ""
            found.add(base)
            for alias in node.names:
                found.add("{}.{}".format(base, alias.name) if base else alias.name)
    # «from game import battle» и «from game.battle import x» сводим к реальным файлам
    resolved = set()
    for name in found:
        while name:
            if name in known:
                resolved.add(name)
                break
            name = name.rpartition(".")[0]
    return resolved


def _dependents_graph(modules: dict) -> dict:
    """Кто импортирует кого: dep → {модули, которые его тянут}."""
    graph = {}
    for name, path in modules.items():
        for dep in _imported_modules(path, set(modules)):
            graph.setdefault(dep, set()).add(name)
    return graph


def _changed_files() -> set:
    """Изменённые, новые и удалённые файлы из git (относительно корня проекта)."""
    changed = set()
    commands = [
        ["git", "status", "--porcelain"],
        ["git", "diff", "--name-only", "HEAD"],
    ]
    for cmd in commands:
        try:
            out = subprocess.run(cmd, cwd=str(ROOT), capture_output=True,
                                 text=True, encoding="utf-8", errors="replace")
        except OSError:
            continue
        if out.returncode != 0:
            continue
        for line in out.stdout.splitlines():
            line = line.strip()
            if not line:
                continue
            # porcelain: «XY path», «R  old -> new»; diff: просто путь
            entry = line[3:].strip() if len(line) > 3 and line[2] == " " else line
            if " -> " in entry:
                entry = entry.split(" -> ", 1)[1]
            changed.add(entry.strip().strip('"').replace("\\", "/"))
    return changed


def _tests_for_changes(modules: dict) -> tuple:
    """(тесты без учёта фильтра, пояснение). Пустой список — тестов правка не задевает."""
    changed = _changed_files()
    if not changed:
        return [], "В рабочей копии нет изменений — гонять нечего."

    touched = set()           # изменённые модули проекта
    direct_tests = set()      # изменённые файлы, которые уже сами тесты
    for rel in changed:
        p = Path(rel)
        if p.parts and p.parts[0] == "scripts" and p.name.startswith("test_"):
            direct_tests.add(p.name)
            continue
        name = ".".join(p.with_suffix("").parts)
        if name.endswith(".__init__"):
            name = name[:-len(".__init__")]
        if name in modules:
            touched.add(name)

    # Один шаг: сам модуль и его прямые потребители. Глубже не идём — цепочка
    # через main/db добирает почти весь набор и экономия исчезает.
    graph = _dependents_graph(modules)
    affected = set(touched)
    for name in touched:
        affected |= graph.get(name, set())

    known = set(modules)

    def _tests_touching(surface: set) -> list:
        found = []
        for path in sorted(TESTS_DIR.glob("test_*.py")):
            if path.name in direct_tests or _imported_modules(path, known) & surface:
                found.append(path)
        return found

    selected = _tests_touching(affected)
    widened = False
    if not selected and touched:
        # Тесты не трогают модуль напрямую — например, экран, до которого доходят
        # только через диспетчер. Тогда идём по всей цепочке импортов: лучше
        # прогнать больше, чем отчитаться «чисто» на пустой выборке.
        widened = True
        # Обходим не только изменённый модуль, а всё, что уже задето: иначе его
        # прямые потребители остались бы в множестве, но никогда не раскрылись.
        queue = list(affected)
        seen = set(affected)
        while queue:
            name = queue.pop()
            for dependent in graph.get(name, ()):
                if dependent not in seen:
                    seen.add(dependent)
                    affected.add(dependent)
                    queue.append(dependent)
        selected = _tests_touching(affected)

    if touched:
        note = "Правки: {}; задето модулей: {}{}.".format(
            ", ".join(sorted(touched)), len(affected),
            " (расширено по цепочке импортов)" if widened else "")
    else:
        note = "Изменены только тесты и вспомогательные файлы."
    return selected, note


def _discover(filter_text: str) -> list:
    tests = sorted(TESTS_DIR.glob("test_*.py"))
    if filter_text:
        needle = filter_text.lower()
        tests = [t for t in tests if needle in t.stem.lower()]
    return tests


# ---------- прогон ----------

def _run_one(path: Path) -> tuple:
    """(успех, вывод, секунды). Таймаут и падение интерпретатора — тоже провал."""
    started = time.perf_counter()
    try:
        proc = subprocess.run(
            [sys.executable, "-X", "utf8", str(path)],
            cwd=str(ROOT),
            env=os.environ,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=PER_TEST_TIMEOUT,
        )
    except subprocess.TimeoutExpired:
        return False, "ПРОВАЛ: тест не уложился в {} с".format(PER_TEST_TIMEOUT), \
            time.perf_counter() - started
    elapsed = time.perf_counter() - started
    output = (proc.stdout or "") + (proc.stderr or "")
    return proc.returncode == 0, output, elapsed


def main() -> int:
    _force_utf8_environment()
    raw_args = sys.argv[1:]
    only_changed = "--changed" in raw_args
    filter_text = " ".join(a for a in raw_args if not a.startswith("--")).strip()

    if only_changed:
        modules = _project_modules()
        tests, note = _tests_for_changes(modules)
        print(note)
        if not tests:
            if "нет изменений" in note:
                return 0
            print("Затронутых тестов нет. Полный набор: python scripts/run_all_tests.py")
            return 0
        # Задето больше половины набора — выборочный режим уже не экономит время,
        # и честнее прогнать всё, чем показывать «зелёно» на урезанной выборке.
        total_tests = len(_discover(""))
        if len(tests) > total_tests * 0.6:
            print("Задето {} из {} — гоняю весь набор.".format(len(tests), total_tests))
            tests = _discover("")
        if filter_text:
            needle = filter_text.lower()
            tests = [t for t in tests if needle in t.stem.lower()]
            if not tests:
                print("Под фильтр «{}» из задетых тестов ничего не нашлось.".format(filter_text))
                return 0
    else:
        tests = _discover(filter_text)
        if not tests:
            print("Тесты не найдены — проверь фильтр:", filter_text)
            return 1

    mode = "затронутые правкой" if only_changed else "все"
    print("Прогон тестов ({}): {} шт.".format(mode, len(tests)))
    failed = []
    total_time = time.perf_counter()
    for path in tests:
        ok, output, elapsed = _run_one(path)
        if ok:
            print("[OK]   {:<48} {:5.1f} с".format(path.name, elapsed))
            continue
        print("[FAIL] {:<48} {:5.1f} с".format(path.name, elapsed))
        failed.append((path, output))
        tail = [ln for ln in output.strip().splitlines() if ln.strip()][-TAIL_LINES:]
        if tail:
            print("   " + "\n   ".join(tail))

    total_time = time.perf_counter() - total_time
    print("-" * 60)
    if failed:
        print("Провалов: {} из {} — {}".format(
            len(failed), len(tests), ", ".join(p.name for p, _ in failed)))
    else:
        print("Все {} тестов пройдены за {:.1f} с.".format(len(tests), total_time))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
