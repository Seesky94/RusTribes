# -*- coding: utf-8 -*-
"""Прогон тестов проекта — все или только затронутые правкой.

Запуск (из корня проекта):
    python scripts/run_all_tests.py                  # все scripts/test_*.py
    python scripts/run_all_tests.py --changed         # только тесты, которых касаются правки в рабочей копии
    python scripts/run_all_tests.py battle --changed   # то же, но с фильтром по имени
    python scripts/run_all_tests.py --only game/units.py screens/army.py   # только то, что правил сейчас
    python scripts/run_all_tests.py --changed --list   # показать выборку и не гонять
    python scripts/run_all_tests.py --jobs 4           # по четыре теста одновременно

Почему есть --only. В рабочей копии обычно лежит несколько тем сразу, и `--changed`
честно видит их все: после мелкой правки он берёт почти весь набор, а если выборка
переваливает за половину — гоняет вообще всё. `--only` заказывает источник правды
явно (те самые файлы, которые сейчас правил), поэтому шаг в работе стоит секунды.
Финальный полный набор никто не отменяет — но он нужен перед коммитом и на
изменениях ядра (баланс, схема БД, роутер), а не после каждой строки.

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

Про --jobs. Каждый тест — отдельный процесс со своей копией живой базы, поэтому
мешать тесты между собой нечего и их можно гонять одновременно. Порядок вывода
меняется на порядок завершения — так и видно, что прогон идёт, а не завис;
провал печатается целиком, как и при одном потоке.

В любом режиме первым идёт `scripts/test_lint.py` — дозор по коду
(`scripts/lint.py`): он читает весь проект целиком за секунду и ловит то, чего
узкая выборка тестов не увидит. Подробнее — в описании самого дозора.

Каждый тест — самостоятельный скрипт с sys.exit-кодом: он и есть источник правды.
"""
import ast
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
from concurrent import futures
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


def _top_names(path: Path) -> set:
    """Имена, которые модуль объявляет или импортирует на верхнем уровне.

    По ним и находится настоящая связь: тест редко импортирует экран напрямую —
    он дёргает его через `main` («m.send_unit_card»), и в списке импортов
    виден только узел. А имя функции в тексте теста — видно.
    """
    try:
        tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
    except (SyntaxError, OSError):
        return set()
    names = set()
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(node.name)
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    names.add(target.id)
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            names.add(node.target.id)
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            for alias in node.names:
                names.add(alias.asname or alias.name.split(".")[-1])
    return names


def _mentioned_names(path: Path) -> set:
    """Все имена и атрибуты, которые встречаются в файле (m.send_unit_card → send_unit_card)."""
    try:
        tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
    except (SyntaxError, OSError):
        return set()
    found = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Name):
            found.add(node.id)
        elif isinstance(node, ast.Attribute):
            found.add(node.attr)
    return found


def _dependents_graph(modules: dict) -> dict:
    """Кто импортирует кого: dep → {модули, которые его тянут}."""
    graph = {}
    for name, path in modules.items():
        for dep in _imported_modules(path, set(modules)):
            graph.setdefault(dep, set()).add(name)
    return graph


def modules_touched(paths) -> list:
    """Из перечисленных путей — те, что есть модули проекта (для пояснений)."""
    modules = _project_modules()
    out = []
    for rel in paths:
        name = ".".join(Path(str(rel)).with_suffix("").parts)
        if name.endswith(".__init__"):
            name = name[:-len(".__init__")]
        if name in modules:
            out.append(name)
    return out


def _only_argument(argv: list) -> list:
    """Пути после `--only …` — заменить git-изменения явным списком.

    Нужно в работе: в рабочей копии копится несколько тем сразу, и `--changed`
    честно видит их все — то есть после каждой мелкой правки берёт почти весь
    набор. С `--only` проверяется именно то, что правил сейчас.
    """
    if "--only" not in argv:
        return []
    rest = []
    for arg in argv[argv.index("--only") + 1:]:
        if arg.startswith("--"):
            break
        rest.append(arg)
    return rest


def _jobs_argument(argv: list) -> tuple:
    """(сколько тестов сразу, токен значения). `--jobs N` — параллельный прогон.

    Возвращается и сам токен: его нужно вычеркнуть из фильтра по имени, иначе
    «--jobs 4» отберёт тесты, в названии которых есть четвёрка.
    """
    if "--jobs" not in argv:
        return 1, None
    for value in argv[argv.index("--jobs") + 1:]:
        if value.isdigit():
            return max(1, int(value)), value
    return 1, None


def _changed_files(explicit: list | None = None) -> set:
    """Изменённые, новые и удалённые файлы из git (относительно корня проекта)."""
    if explicit:
        return {p.strip().strip('"').replace("\\", "/") for p in explicit if p.strip()}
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


def _tests_for_changes(modules: dict, explicit: list | None = None) -> tuple:
    """(тесты без учёта фильтра, пояснение). Пустой список — тестов правка не задевает."""
    changed = _changed_files(explicit)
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

    graph = _dependents_graph(modules)
    known = set(modules)
    tests_all = sorted(TESTS_DIR.glob("test_*.py"))

    # Сами изменённые модули — плюс только те потребители, что не «узлы». Узел
    # (db, main, battle — их тянут больше четверти тестов) ничего не уточняет:
    # через него в выборку уезжает почти весь набор, а связи с правкой нет.
    own_names = {}
    for name, path in modules.items():
        own_names[name] = _top_names(path)
    hub_limit = max(6, int(len(tests_all) * 0.25))
    test_imports = {p: _imported_modules(p, known) for p in tests_all}
    importers_count = {}
    for name in modules:
        importers_count[name] = sum(1 for deps in test_imports.values() if name in deps)
    hubs = {name for name, n in importers_count.items() if n > hub_limit}

    # Имя, определённое ровно в одном модуле, — верный след: тест, который его
    # упоминает, этот модуль и проверяет (даже если дёргает его через main).
    name_owner = {}
    for name, names in own_names.items():
        for token in names:
            name_owner.setdefault(token, []).append(name)
    tokens_of = {p: _mentioned_names(p) for p in tests_all}

    def _tests_touching(surface: set, by_name: bool = False) -> list:
        found = []
        for path in tests_all:
            if path.name in direct_tests or test_imports[path] & surface:
                found.append(path)
                continue
            if not by_name:
                continue
            for token in tokens_of[path]:
                owners = name_owner.get(token)
                if owners and len(owners) == 1 and owners[0] in surface:
                    found.append(path)
                    break
        return found

    # Ступень 1: тесты, которые импортируют изменённый модуль или называют его
    # функции и данные. Это точный след правки и обычно десяток тестов.
    selected = _tests_touching(set(touched), by_name=True)
    widened = False
    if not selected and touched:
        # Ступень 2: через прямых потребителей, но только не «узлы»: узел (db,
        # main, battle) тянет больше четверти набора, и через него в выборку
        # уезжает почти всё — именно так отбор раздувался до полного набора.
        widened = True
        affected = set(touched)
        for name in touched:
            affected |= {d for d in graph.get(name, set()) if d not in hubs}
        selected = _tests_touching(affected, by_name=True)
        # Ступень 3: совсем по всей цепочке — лучше прогнать больше, чем
        # отчитаться «чисто» на пустой выборке.
        if not selected:
            queue = list(affected)
            seen = set(affected)
            while queue:
                name = queue.pop()
                for dependent in graph.get(name, ()):
                    if dependent not in seen:
                        seen.add(dependent)
                        affected.add(dependent)
                        queue.append(dependent)
            selected = _tests_touching(affected, by_name=True)
        affected = affected

    if touched:
        note = "Правки: {}; тестов по следу правки: {}{}.".format(
            ", ".join(sorted(touched)), len(selected),
            " (точного следа не нашлось — расширено по потребителям)" if widened else "")
    elif explicit and direct_tests:
        note = "Изменены только тесты из списка — гоняю их."
    elif explicit:
        note = "В списке --only нет модулей проекта — тестов по следу не нашлось."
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

LIVE_DB = ROOT / "data" / "game.db"


def _isolated_db() -> tuple:
    """Свежая копия живой базы на один тест: (каталог, путь).

    Больше семидесяти тестов не подменяют ``db.DB_PATH`` и до сих пор работали
    в живой ``data/game.db``. Из-за этого они писали в общую базу и иногда падали
    друг из-за друга (и из-за запущенного бота с его свиперами) — на одном и том
    же коде прогон давал то 176/176, то 175/176 у разных, несвязанных тестов.

    Даём каждому тесту его копию. Копируем не файлом, а через backup API sqlite:
    обычный copy может не забрать данные, ещё лежащие в WAL-журнале.
    """
    tmpdir = tempfile.mkdtemp(prefix=DB_DIR_PREFIX)
    path = Path(tmpdir) / "game.db"
    if LIVE_DB.exists():
        src = sqlite3.connect(str(LIVE_DB))
        dst = sqlite3.connect(str(path))
        try:
            src.backup(dst)
        finally:
            src.close()
            dst.close()
    # Если живой базы нет — тест стартует с чистого листа и создаёт схему сам.
    return tmpdir, str(path)


# Если прогон убьют извне (Ctrl+C, закрытая консоль), `finally` не успеет убрать
# каталог теста, и копии базы (по ~1 МБ) копятся во временной папке.
DB_DIR_PREFIX = "rpg_test_db_"
STALE_DB_AGE = 2 * 60 * 60  # секунды: моложе — ещё чей-то живой прогон


def _sweep_stale_dbs() -> None:
    """Убирает копии баз, оставшиеся от убитых прогонов."""
    now = time.time()
    for entry in Path(tempfile.gettempdir()).glob(DB_DIR_PREFIX + "*"):
        try:
            if now - entry.stat().st_mtime < STALE_DB_AGE:
                continue
            shutil.rmtree(entry, ignore_errors=True)
        except OSError:
            pass


# Аварийное завершение процесса Windows (в десятичном виде): 0xC0000005 —
# нарушение доступа, 0xC0000409 — переполнение буфера, 0xC00000FD — стек.
EXIT_CRASH_CODES = {3221225477, 3221226505, 3221225725}


def _attempt(path: Path, env: dict) -> tuple:
    """(успех, вывод, код_аварии). Код аварии — только для срыва, не для провала."""
    try:
        proc = subprocess.run(
            # -u: без буферизации. Если процесс сорвётся на выходе, его печать уже
            # ушла в вывод, и видно, прошли ли проверки. С буфером она теряется,
            # и падение выглядит как «тест молча не сделал ничего».
            [sys.executable, "-u", "-X", "utf8", str(path)],
            cwd=str(ROOT),
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=PER_TEST_TIMEOUT,
        )
    except subprocess.TimeoutExpired:
        return False, "ПРОВАЛ: тест не уложился в {} с".format(PER_TEST_TIMEOUT), None
    output = (proc.stdout or "") + (proc.stderr or "")
    if proc.returncode == 0:
        return True, output, None
    crash = proc.returncode if proc.returncode in EXIT_CRASH_CODES else None
    if crash:
        output += ("\nКОД ВОЗВРАТА: {} (аварийное завершение процесса)"
                   .format(proc.returncode))
    return False, output, crash


def _run_one(path: Path) -> tuple:
    """(успех, вывод, секунды). Таймаут и аварийное завершение — тоже провал."""
    started = time.perf_counter()
    tmpdir, db_path = _isolated_db()
    env = dict(os.environ)
    # db.py читает эту переменную при импорте: тесты со своей БД её перебьют
    # своим db.DB_PATH, остальные честно работают в изолированной копии.
    env["RPG_DB_PATH"] = db_path
    # Прогон молчит в чате: тест может взять id живого игрока (разбор доставки
    # повторяет доставку на копии базы) — и весть уйдёт ему по-настоящему.
    env["MY_RPG_SILENT"] = "1"
    try:
        ok, output, crash = _attempt(path, env)
        if ok:
            # Успех: вывод теста не показываем — в отчёт идёт только заметка
            # о повторе (если он был).
            return True, "", time.perf_counter() - started
        if crash:
            # На Windows интерпретатор иногда срывается уже на СВОЁМ закрытии:
            # aiosqlite держит рабочий поток, пока Python гасит процесс. Тест при
            # этом все проверки проходит, но выходит с 0xC0000005 — и в полном
            # прогоне это каждый раз другой, случайный тест. Отделяем аварию
            # от провала вторым заходом: настоящий краш упадёт и во второй раз.
            ok2, output2, _crash2 = _attempt(path, env)
            if ok2:
                return True, "⚑ срыв при закрытии процесса (код {}), повтор прошёл".format(crash), \
                    time.perf_counter() - started
            ok, output = ok2, output2
        return ok, output, time.perf_counter() - started
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


def _print_result(path: Path, ok: bool, output: str, elapsed: float, failed: list) -> None:
    """Отчёт по одному тесту. Провал печатается целиком, успех — молча."""
    if ok:
        # У прошедшего со второго захода в output лежит пометка о срыве —
        # показываем её, чтобы «⚑» не прятался за обычным OK.
        note = "  " + output.strip() if output.strip() else ""
        print("[OK]   {:<48} {:5.1f} с{}".format(path.name, elapsed, note))
        return
    print("[FAIL] {:<48} {:5.1f} с".format(path.name, elapsed))
    failed.append((path, output))
    tail = [ln for ln in output.strip().splitlines() if ln.strip()][-TAIL_LINES:]
    if tail:
        print("   " + "\n   ".join(tail))


def main() -> int:
    _force_utf8_environment()
    raw_args = sys.argv[1:]
    only_changed = "--changed" in raw_args or "--only" in raw_args
    explicit = _only_argument(raw_args)
    jobs, jobs_value = _jobs_argument(raw_args)
    # --list: показать выборку и выйти — чтобы «--changed» не превращался в гадание.
    list_only = "--list" in raw_args
    # Фильтр по имени теста — слова без флагов, кроме путей из --only.
    explicit_set = set(explicit)
    filter_text = " ".join(a for a in raw_args
                           if not a.startswith("--")
                           and a not in explicit_set
                           and a != jobs_value).strip()

    if only_changed:
        modules = _project_modules()
        tests, note = _tests_for_changes(modules, explicit)
        print(note)
        if not tests:
            if "нет изменений" in note:
                return 0
            if explicit and not modules_touched(explicit):
                print("В списке --only нет модулей проекта — проверять нечего "
                      "(служебные файлы и документация тестов не требуют).")
                return 0
            print("Затронутых тестов нет. Полный набор: python scripts/run_all_tests.py")
            return 0
        # Задето больше половины набора — выборочный режим уже не экономит время,
        # и честнее прогнать всё, чем показывать «зелёно» на урезанной выборке.
        # С явным списком (`--only`) порога нет: его просят именно чтобы сузить.
        total_tests = len(_discover(""))
        if not explicit and len(tests) > total_tests * 0.6:
            print("Задето {} из {} — гоняю весь набор.".format(len(tests), total_tests))
            tests = _discover("")
        if filter_text:
            needle = filter_text.lower()
            tests = [t for t in tests if needle in t.stem.lower()]
            if not tests:
                print("Под фильтр «{}» из задетых тестов ничего не нашлось.".format(filter_text))
        if list_only:
            for t in tests:
                print("   " + t.name)
            print("Всего: {} тестов (--list: не гоняю).".format(len(tests)))
            return 0
    else:
        tests = _discover(filter_text)
        if not tests:
            print("Тесты не найдены — проверь фильтр:", filter_text)
            return 1

    # Дозор по коду идёт первым всегда: он за секунду читает весь проект и ловит
    # то, чего узкая выборка тестов не увидит (импорт в никуда после переноса
    # кода, опечатка в модуле, лишний import). В полном наборе он и так есть.
    lint_test = TESTS_DIR / "test_lint.py"
    if lint_test.exists() and lint_test not in tests:
        tests = [lint_test] + list(tests)

    _sweep_stale_dbs()
    mode = "затронутые правкой" if only_changed else "все"
    print("Прогон тестов ({}): {} шт.{}".format(
        mode, len(tests), ", по {} сразу".format(jobs) if jobs > 1 else ""))
    failed = []
    total_time = time.perf_counter()
    if jobs > 1:
        # Тесты независимы (у каждого своя копия базы), а сборка вывода блокирует
        # поток — так что потоки раннера тут безопасны и работают как надо.
        with futures.ThreadPoolExecutor(max_workers=jobs) as pool:
            running = {pool.submit(_run_one, path): path for path in tests}
            for finished in futures.as_completed(running):
                ok, output, elapsed = finished.result()
                _print_result(running[finished], ok, output, elapsed, failed)
    else:
        for path in tests:
            ok, output, elapsed = _run_one(path)
            _print_result(path, ok, output, elapsed, failed)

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
