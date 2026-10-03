# -*- coding: utf-8 -*-
"""Сторож мёртвого кода: в `game/`, `screens/` и корневых модулях не должно
оставаться имён, которые никто не зовёт.

Зачем. Мёртвый код в игре не безобиден: он обещает механику, которой нет
(`config.ESTATE_SPAWN_CHANCE` настраивал появление владений, а число жило в
sweepers), и путает при чтении — `MarchType.description` был единственным
описанием маршей, но не выводился нигде. Разбор идёт по AST, а не по глазам:

- имя уровня модуля (функция, класс, константа) живо, если встречается где угодно,
  кроме собственного объявления; тесты считаются наравне с кодом, иначе под нож
  уйдут `can_attack` и `scout_duration`, которых живые модули не зовут;
- поле датакласса живо, если его имя где-то упомянуто, кроме объявления;
- импорт жив, если имя встречается в файле вне import-строк.

`main.py` из проверок исключён намеренно: тесты тянут из него имена
(`main.config`, `main.UNITS`, `main.UNIT_BY_CODE`, `main.worldmap`) — это
фактический публичный фасад, а не свалка. Разбор по тексту, а не по `getattr`:
динамического диспетчера по строкам в проекте нет (это стережёт и он сам).

Проверять быстро и точно не выйдет на глаз — `test_dead_code` гоняется полным
набором (`python scripts/run_all_tests.py`), а не выборочным `--only`.
"""
import ast
import os
import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

SKIP_DIRS = {".git", "__pycache__", "backups", "data", "logs", "docs", ".venv",
             "node_modules", ".idea", ".mypy_cache", ".pytest_cache"}

# Файл-фасад: тесты берут из него имена (см. докстроку), поэтому его импорты
# и объявления не проверяются.
FACADE = {"main.py"}

# Имена, которые нарочно живут без вызовов. Пусто — и это проверка сама по себе:
# попал сюда — расскажи в коммите почему.
KEEP = set()


def _projects_files():
    """Все .py проекта, кроме служебных папок и (отдельно) тестов."""
    for dirpath, dirs, files in os.walk(ROOT):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        for name in sorted(files):
            if name.endswith(".py"):
                yield Path(dirpath) / name


def _rel(path: Path) -> str:
    return str(path.relative_to(ROOT)).replace(os.sep, "/")


def _sources():
    """Текст всех .py — и продакшн, и тестов: упоминание в тесте считается живым."""
    return {path: path.read_text(encoding="utf-8", errors="replace")
            for path in _projects_files()}


def _production(source):
    return [path for path in source
            if not _rel(path).startswith("scripts/") and _rel(path) not in FACADE]


def _module_names(path, text):
    """Объявленные на верхнем уровне имена: функции, классы, константы."""
    names = []
    for node in ast.parse(text).body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.append(node.name)
        elif isinstance(node, ast.Assign):
            names += [t.id for t in node.targets if isinstance(t, ast.Name)]
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            names.append(node.target.id)
    return [name for name in names if not name.startswith("__")]


def _field_names(path, text):
    """Поля датаклассов: объявления с аннотацией внутри класса."""
    found = []
    for node in ast.walk(ast.parse(text)):
        if not isinstance(node, ast.ClassDef):
            continue
        for statement in node.body:
            if isinstance(statement, ast.AnnAssign) and isinstance(statement.target, ast.Name):
                found.append("{}.{}".format(node.name, statement.target.id))
    return found


_WORD = re.compile(r"\w+")


def _word_counts(text):
    """Сколько раз встречается каждое слово текста.

    Раньше на каждое имя гонялась регулярка по всему корпусу сразу, и проверка
    вырастала квадратично: один этот файл тянул полный набор минуту с лишним.
    Разбор идёт по словам — смысл тот же, что у `\\bимя\\b`, только один проход.
    """
    return Counter(_WORD.findall(text))


def _mentions(counts, name):
    return counts.get(name, 0)


def _dead_module_names():
    source = _sources()
    counts = _word_counts("\n".join(source.values()))
    dead = []
    for path in _production(source):
        text = source[path]
        for name in _module_names(path, text):
            if name in KEEP:
                continue
            if _mentions(counts, name) <= 1:
                dead.append("{}: {}".format(_rel(path), name))
    return sorted(dead)


def _dead_fields():
    source = _sources()
    counts = _word_counts("\n".join(source.values()))
    dead = []
    for path in _production(source):
        text = source[path]
        for field in _field_names(path, text):
            short = field.split(".", 1)[1]
            if short in KEEP:
                continue
            if _mentions(counts, short) <= 1:
                dead.append("{}: {}".format(_rel(path), field))
    return sorted(dead)


def _dead_imports():
    source = _sources()
    dead = []
    for path in _production(source):
        text = source[path]
        code = "\n".join(line for line in text.splitlines()
                         if not re.match(r"\s*(import|from)\s", line))
        counts = _word_counts(code)
        for node in ast.walk(ast.parse(text)):
            if isinstance(node, ast.Import):
                aliases = [(a.asname or a.name.split(".")[0], "import " + a.name) for a in node.names]
            elif isinstance(node, ast.ImportFrom):
                if any(a.name == "*" for a in node.names):
                    continue
                aliases = [(a.asname or a.name, "from {} import {}".format(node.module, a.name))
                           for a in node.names]
            else:
                continue
            for name, line in aliases:
                if name in KEEP:
                    continue
                if _mentions(counts, name) == 0:
                    dead.append("{}: {}".format(_rel(path), line))
    return sorted(dead)


def test_no_dead_module_names():
    dead = _dead_module_names()
    assert not dead, "мертвые имена уровня модуля:\n  " + "\n  ".join(dead)
    print("1. ни одной мёртвой функции или константы в game/ и screens/: OK")


def test_no_dead_fields():
    dead = _dead_fields()
    assert not dead, "мертвые поля датаклассов:\n  " + "\n  ".join(dead)
    print("2. ни одного мёртвого поля у датаклассов: OK")


def test_no_dead_imports():
    dead = _dead_imports()
    assert not dead, "мертвые импорты:\n  " + "\n  ".join(dead)
    print("3. ни одного мёртвого импорта: OK")


def test_keep_is_honest():
    """Исключения должны быть объяснены: молчаливое «оставлю на всякий случай» — нет."""
    assert not KEEP, "KEEP не пуст: напиши в докстроке, почему имя оставлено: " + ", ".join(sorted(KEEP))
    print("4. список исключений пуст — исключений нет: OK")


if __name__ == "__main__":
    test_no_dead_module_names()
    test_no_dead_fields()
    test_no_dead_imports()
    test_keep_is_honest()
    print("\nТЕСТ МЁРТВОГО КОДА: OK")
