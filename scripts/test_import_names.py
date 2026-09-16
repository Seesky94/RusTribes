# -*- coding: utf-8 -*-
"""Сторож целостности импортов: каждое имя из модуля проекта обязано в нём быть.

Зачем. Поломка «⚠ Не удалось выполнить команду» на кнопке «Город» стоила часа
разбора: в логе лежал `ImportError: cannot import name 'CITY_STORM_EDGE' from
'game.balance'` — константу убрали из `balance.py`, а `battle.py` её по-прежнему
берёт. Ошибка видна только тогда, когда до этого места дойдёт игрок, потому что
часть модулей подтягивается лениво, из глубины функций (`game.battle` приходит в
`screens.profile` через `city_attack`).

Как ловим. Разбор по AST берёт все import-строки проекта — вместе с теми, что
спрятаны в функциях, — импортирует каждый названный модуль и сверяет имена с тем,
что модуль объявляет на самом деле. Пропавшая зависимость, опечатка в имени или
модуль, который вообще перестал импортироваться, называются здесь с номером
строки, а не в чате у игрока. Импорт модулей идёт настоящий (`importlib`), а не
`getattr` по файлу: так проверяются и пере-экспорты вроде `game.battle.MAX_ROUNDS`,
которые приходят из `balance.py`.
"""
import ast
import importlib
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

SKIP_DIRS = {".git", "__pycache__", "backups", "data", "logs", "docs", ".venv",
             "node_modules", ".idea", ".mypy_cache", ".pytest_cache", ".tmp_head"}
# Пакеты проекта: имена из них и есть то, что мы стережём.
PROJECT_PACKAGES = ("game", "screens")
# Корневые модули проекта, к которым обращаются по имени.
PROJECT_MODULES = ("config", "db", "runtime", "db_queries", "main")


def _project_files():
    for path in sorted(ROOT.rglob("*.py")):
        if any(part in SKIP_DIRS for part in path.parts):
            continue
        yield path


def _is_project_module(name: str) -> bool:
    if not name:
        return False
    head = name.split(".")[0]
    return head in PROJECT_PACKAGES or name in PROJECT_MODULES


def _rel(path: Path) -> str:
    try:
        return path.relative_to(ROOT).as_posix()
    except ValueError:
        return str(path)


def _imports(path: Path):
    """(номер строки, модуль, имя) для каждой import-строки из проекта."""
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            if node.level or not _is_project_module(node.module or ""):
                continue
            for alias in node.names:
                if alias.name != "*":
                    yield node.lineno, node.module, alias.name
        elif isinstance(node, ast.Import):
            for alias in node.names:
                if _is_project_module(alias.name):
                    yield node.lineno, alias.name, ""


def main() -> int:
    broken = []
    checked = 0
    modules = {}
    files = list(_project_files())

    def module_of(name):
        if name not in modules:
            try:
                modules[name] = importlib.import_module(name)
            except Exception as exc:  # синтаксис, пропавшая зависимость
                modules[name] = "{}: {}".format(type(exc).__name__, exc)
        return modules[name]

    for path in files:
        for line, name, attr in _imports(path):
            checked += 1
            module = module_of(name)
            if isinstance(module, str):
                broken.append((_rel(path), line, name, attr,
                               "модуль не импортируется — {}".format(module)))
                continue
            if not attr or hasattr(module, attr):
                continue
            # «from game import achievements» тянет не имя, а подмодуль:
            # проверяем его как модуль, а не как атрибут пакета.
            if not isinstance(module_of("{}.{}".format(name, attr)), str):
                continue
            broken.append((_rel(path), line, name, attr,
                           "в модуле нет такого имени"))

    if broken:
        print("Сломанные импорты ({}):".format(len(broken)))
        for file, line, name, attr, why in broken:
            print("  {}:{} — from {} import {}: {}".format(file, line, name, attr, why))
        return 1

    print("Импортов из проекта проверено: {} в {} файлах — все имена на месте. OK".format(
        checked, len(files)))

    # Та же проверка, но живым импортом — как её делает сам бот на старте
    # (`runtime.check_project_modules`). Разбор по AST не видит модулей, которые
    # падают на своём коде, а не на именах: циклический импорт, ошибка в теле.
    from runtime import check_project_modules
    failed = check_project_modules()
    if failed:
        print("Модули, которые не импортируются ({}):".format(len(failed)))
        for module, error in failed:
            print("  {} — {}".format(module, error))
        return 1
    print("Стартовая проверка (импорт всех модулей проекта): OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
