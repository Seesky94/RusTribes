# -*- coding: utf-8 -*-
"""Дозор по коду: то, чего тесты не читают, а глазами не видно.

Зачем свой, а не готовый линтер. Ruff и flake8 в проект не поставлены, а тащить
пакет в системный Python ради одной проверки — лишняя зависимость: машина играет
роль сервера, и чем меньше в ней внешнего, тем спокойнее. Здесь ровно те проверки,
которые нужны этому коду:

* файл вообще читается интерпретатором — опечатка видна сразу, а не на кнопке;
* импорт своего модуля ведёт к существующему файлу и к существующему имени: после
  чисток и переносов это самая частая поломка, и ловится она только на импорте;
* импорт, которого никто не использует (учитывая реэкспорт: ``main.py`` намеренно
  держит имена для тестов, поэтому смотрим ещё и весь проект);
* голый ``except:`` и изменяемые значения по умолчанию (``def f(x=[])``) — ошибки,
  которые всплывают далеко от места;
* имя, объявленное в модуле дважды: вторая функция молча закрывает первую;
* ``print`` вместо лога в ``game/`` и ``screens/`` — там игрок читает ответы бота.

Проверки двух тяжестей: **ошибка** ломает прогон, **заметка** идёт в отчёт, но
провалом не считается. В заметках — лишние импорты и двойные имена: их порядок
наводился и раньше, и ронять из-за них прогон было бы шумом.

Запуск:
    python scripts/lint.py                 # весь проект
    python scripts/lint.py game/battle.py  # только эти файлы

Отдельно от `scripts/test_import_names.py`: тот стережёт только целостность
импортов (имя из модуля проекта обязано в модуле быть) и делает это живым
импортом, а дозор смотрит шире — на лишний импорт, голый `except`, изменяемое
умолчание и `print` там, где ответ пишется логом. Сверка идёт разбором AST,
поэтому дозор видит и код, который никто не импортирует (например, разовые
пробы в `scripts/`), и стоит секунды. Проверка существования имени тут тоже
есть — она нужна потому, что дозор сам себя проверяет на подложном файле.
"""
import ast
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKIP_DIRS = {".git", "__pycache__", "backups", "data", "logs", ".vkbottle",
             ".pytest_cache", "venv", ".venv", "reference"}
# Где ответ игроку пишет лог, а не консоль: там print — ошибка.
LOG_ONLY_DIRS = ("game", "screens")

ERROR = "ошибка"
NOTE = "заметка"

# Имена, которые в проверке «есть ли такое имя в модуле» могут приходить
# не из самого модуля: их подставляет Python или они берутся из звёздочного
# импорта. Без этого списка дозор ругался бы на честные строки.
_BUILTIN_OK = {"__all__", "annotations"}


class Finding:
    """Одна находка дозора."""

    def __init__(self, level, path, line, text):
        self.level = level
        self.path = path
        self.line = line
        self.text = text

    def __repr__(self):
        return "{} {}:{} — {}".format(self.level, self.path, self.line, self.text)


# ---------- разбор файлов ----------

def _relative(path) -> str:
    """Путь к файлу от корня проекта — в отчёте он читается лучше полного."""
    try:
        return str(Path(path).resolve().relative_to(ROOT)).replace("\\", "/")
    except ValueError:
        return str(path).replace("\\", "/")


def project_files(paths=None) -> list:
    """Все файлы проекта на разбор, если список не задан руками."""
    if paths:
        out = []
        for p in paths:
            p = Path(p)
            if p.is_dir():
                out.extend(sorted(p.rglob("*.py")))
            elif p.suffix == ".py":
                out.append(p)
        return [p for p in out if not _skipped(p)]

    out = []
    for path in sorted(ROOT.rglob("*.py")):
        if _skipped(path):
            continue
        out.append(path)
    return out


def _skipped(path: Path) -> bool:
    parts = set(path.parts)
    if parts & SKIP_DIRS:
        return True
    return any(part in SKIP_DIRS for part in path.parts)


def _parse(path: Path):
    """(дерево, текст) или (None, причина) — если файл не читается."""
    try:
        src = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        return None, "не читается: {}".format(exc)
    try:
        return ast.parse(src), src
    except SyntaxError as exc:
        return None, "синтаксис: {} (строка {})".format(exc.msg, exc.lineno)


def module_map() -> dict:
    """Карта «имя модуля → файл»: game.units, screens.army, db_queries, main…"""
    out = {}
    for folder in ("game", "screens"):
        for path in sorted((ROOT / folder).glob("*.py")):
            out["{}.{}".format(folder, path.stem)] = path
    for path in sorted(ROOT.glob("*.py")):
        out[path.stem] = path
    return out


def _bound_names(tree) -> set:
    """Все имена, которые модуль вообще объявляет (щедро — чтобы не пугать зря)."""
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and isinstance(node.ctx, (ast.Store,)):
            names.add(node.id)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(node.name)
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            for alias in node.names:
                names.add(alias.asname or alias.name.split(".")[0])
        elif isinstance(node, (ast.arg,)):
            names.add(node.arg)
        elif isinstance(node, ast.ExceptHandler) and node.name:
            names.add(node.name)
        elif isinstance(node, ast.Global):
            names.update(node.names)
    return names


def used_names(tree) -> set:
    """Имена, которые модуль реально читает: ссылки, атрибуты, строки."""
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Name):
            names.add(node.id)
        elif isinstance(node, ast.Attribute):
            names.add(node.attr)
            base = node
            while isinstance(base, ast.Attribute):
                base = base.value
            if isinstance(base, ast.Name):
                names.add(base.id)
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            names.add(node.value)
    return names


def _imported(tree) -> list:
    """(строка, местное имя, имя в чужом модуле, откуда) по каждому импорту.

    Местное имя и имя в чужом модуле различаются, когда импорт переименован
    (``from game.wall import wall_def as _wall_def``): в своём файле живёт
    ``_wall_def``, а в game/wall.py — ``wall_def``. Спрашивать чужой модуль надо
    о втором, а «лишний импорт» считать по первому.
    """
    out = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                out.append((node.lineno, alias.asname or alias.name.split(".")[0],
                            alias.name, None))
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            dotted = "." * node.level + module
            for alias in node.names:
                out.append((node.lineno, alias.asname or alias.name,
                            alias.name if alias.asname else "", dotted))
    return out


# ---------- проверки ----------

def check_file(path: Path, known: dict, foreign_names: set) -> list:
    """Находки по одному файлу. ``foreign_names`` — имена, нужные другим файлам."""
    findings = []
    rel = _relative(path)
    tree, src = _parse(path)
    if tree is None:
        findings.append(Finding(ERROR, rel, 0, src))
        return findings

    inside = used_names(tree)
    bound = _bound_names(tree)
    is_log_only = rel.split("/")[0] in LOG_ONLY_DIRS
    self_module = _self_module(rel)

    seen = {}
    for node in tree.body:
        name = getattr(node, "name", None)
        if name and isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            if name in seen:
                findings.append(Finding(
                    NOTE, rel, node.lineno,
                    "имя {} объявлено дважды (первое — строка {})".format(name, seen[name])))
            seen[name] = node.lineno

    for lineno, name, original, dotted in _imported(tree):
        if name == "*":
            continue
        if name not in inside and name not in foreign_names and name not in _BUILTIN_OK:
            findings.append(Finding(NOTE, rel, lineno, "лишний импорт: {}".format(name)))

        target = None
        if dotted and dotted.lstrip(".").startswith(("game.", "screens.")):
            dotted = dotted.lstrip(".")
            target = known.get(dotted)
            if target is None:
                findings.append(Finding(ERROR, rel, lineno,
                                        "нет модуля {} — импорт ведёт в никуда".format(dotted)))
                continue
            if self_module == dotted:
                findings.append(Finding(ERROR, rel, lineno,
                                        "модуль импортирует сам себя"))
                continue
        if target is None:
            continue
        target_tree, _target_src = _parse(target)
        if target_tree is None:
            continue
        wanted = original or name
        if wanted not in _bound_names(target_tree):
            findings.append(Finding(
                ERROR, rel, lineno,
                "в {} нет имени {}".format(dotted, wanted)))

    for node in ast.walk(tree):
        if isinstance(node, ast.ExceptHandler) and node.type is None:
            findings.append(Finding(ERROR, rel, node.lineno,
                                    "голый except: — перехватит и Ctrl+C, и опечатку"))
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            defaults = [d for d in list(node.args.defaults) +
                        [x for x in node.args.kw_defaults if x] if d is not None]
            for default in defaults:
                if isinstance(default, (ast.List, ast.Dict, ast.Set)):
                    findings.append(Finding(
                        ERROR, rel, node.lineno,
                        "изменяемое значение по умолчанию в {}".format(node.name)))
                elif (isinstance(default, ast.Call) and
                      getattr(default.func, "id", "") in ("list", "dict", "set")):
                    findings.append(Finding(
                        ERROR, rel, node.lineno,
                        "изменяемое значение по умолчанию в {}".format(node.name)))
        if is_log_only and isinstance(node, ast.Call):
            func = node.func
            if isinstance(func, ast.Name) and func.id == "print":
                findings.append(Finding(ERROR, rel, node.lineno,
                                        "print в {} — ответ игроку пишется логом".format(rel.split("/")[0])))
    return findings


def _self_module(rel: str) -> str:
    """Имя модуля по пути от корня: game/battle.py → game.battle."""
    parts = rel[:-3].split("/")
    if len(parts) >= 2 and parts[0] in ("game", "screens"):
        return "{}.{}".format(parts[0], parts[1])
    return parts[-1]


def run_lint(paths=None) -> list:
    """Все находки по проекту (или по названным файлам)."""
    files = project_files(paths)
    known = module_map()

    parsed = {}
    for path in files:
        tree, _src = _parse(path)
        parsed[path] = tree

    # Имена, которые читает кто-то другой: по ним живёт реэкспорт (main.py держит
    # имена для тестов), и называть такой импорт лишним было бы неправдой.
    foreign = set()
    for path, tree in parsed.items():
        if tree is not None:
            foreign |= used_names(tree)

    findings = []
    for path in files:
        findings.extend(check_file(path, known, foreign))
    return findings


# ---------- отчёт ----------

def format_report(findings: list, files: int) -> str:
    """Отчёт дозора: сперва ошибки, потом заметки, у каждой — место в файле."""
    errors = [f for f in findings if f.level == ERROR]
    notes = [f for f in findings if f.level == NOTE]
    head = "{} файлов — ошибок {}, заметок {}".format(files, len(errors), len(notes))
    if not errors:
        head = "✅ " + head
    else:
        head = "❌ " + head
    lines = [head]
    for group, title in ((errors, "Ошибки:"), (notes, "Заметки:")):
        if not group:
            continue
        lines.append(title)
        for f in sorted(group, key=lambda x: (x.path, x.line)):
            lines.append("   {}:{} — {}".format(f.path, f.line, f.text))
    return "\n".join(lines)


def main() -> int:
    args = [a for a in sys.argv[1:] if not a.startswith("-")]
    findings = run_lint(args or None)
    files = len(project_files(args or None))
    print(format_report(findings, files))
    return 1 if any(f.level == ERROR for f in findings) else 0


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass
    sys.exit(main())
