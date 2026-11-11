# -*- coding: utf-8 -*-
"""Вложенные соединения с БД — сторож и регресс на «database is locked».

Что стережём:

1. Структурно: внутри блока `async with aiosqlite.connect(...)` никто не должен
   звать функции работы с БД, которые ОТКРЫВАЮТ СВОЁ соединение. Второе
   соединение под первым не дождётся блокировки записи: первое держит её и
   отпустит только после возврата второго. Это чистая самоблокировка —
   «database is locked» ровно через таймаут (5 с), и всё это время стоят
   остальные свипы бота. Помощник, которому соединение передали аргументом
   (`_thin_wild_estates(db)`), — правильный случай, он не нарушение.

2. Поведенчески: `finish_researches_due` с несколькими созревшими
   исследованиями завершается мгновенно (раньше — по 5 секунд на каждое
   следующее), учёная степень записывается, очередь исследований пустеет.

Тест выполняется на временной базе, живые данные не трогает.
"""
import ast
import asyncio
import os
import sys
import tempfile
import time
from pathlib import Path

os.environ.setdefault("PYTHONIOENCODING", "utf-8")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import aiosqlite
import db
from game.sciences import SCIENCES


# ---------- структурный сторож ----------

_SKIP_DIRS = {".git", "__pycache__", "backups", "data", "logs", "scripts", ".pytest_cache", ".vkbottle"}
# Чистые помощники: соединений не открывают, в проверке не участвуют.
_PURE = {"_path", "_default_levels"}


def _db_function_names() -> set:
    names = set()
    for fname in sorted(p.name for p in ROOT.glob("db_*.py")):
        tree = ast.parse((ROOT / fname).read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, (ast.AsyncFunctionDef, ast.FunctionDef)):
                names.add(node.name)
    return names - _PURE


def _is_connect(node) -> bool:
    return (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
            and node.func.attr == "connect")


def _called_name(node):
    if not isinstance(node, ast.Call):
        return None
    if isinstance(node.func, ast.Name):
        return node.func.id
    if isinstance(node.func, ast.Attribute):
        return node.func.attr
    return None


def _gets_same_connection(call, conn_name) -> bool:
    """Вызов получил то же соединение аргументом — второе он не открывает."""
    if not conn_name:
        return False
    for arg in getattr(call, "args", []):
        if isinstance(arg, ast.Name) and arg.id == conn_name:
            return True
    for kw in getattr(call, "keywords", []):
        if isinstance(kw.value, ast.Name) and kw.value.id == conn_name:
            return True
    return False


def _nested_calls(path: Path, db_names: set) -> list:
    """[(функция, вызванная_под_замком, строка)] — обращения к БД под чужим соединением."""
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except SyntaxError:
        return []
    found = []
    for fn in [n for n in ast.walk(tree) if isinstance(n, ast.AsyncFunctionDef)]:
        for node in ast.walk(fn):
            if not isinstance(node, ast.AsyncWith):
                continue
            for item in node.items:
                if not _is_connect(item.context_expr):
                    continue
                target = item.optional_vars
                conn_name = target.id if isinstance(target, ast.Name) else None
                # Аргумент самого connect (например, `_path()`) — не вложенный вызов.
                skip = {id(sub) for sub in ast.walk(item.context_expr)}
                for sub in ast.walk(node):
                    if id(sub) in skip:
                        continue
                    called = _called_name(sub)
                    if called in db_names and not _gets_same_connection(sub, conn_name):
                        found.append((fn.name, called, sub.lineno))
    return found


def check_no_nesting(fails: int) -> int:
    db_names = _db_function_names()
    hits = []
    for path in sorted(ROOT.rglob("*.py")):
        rel = path.relative_to(ROOT)
        if any(part in _SKIP_DIRS for part in rel.parts[:-1]):
            continue
        if rel.parts and rel.parts[0] == "scripts":
            continue
        for fn, called, line in _nested_calls(path, db_names):
            hits.append("{}:{} {}() -> {}()".format(rel, line, fn, called))
    if hits:
        print("ПРОВАЛ: под открытым соединением зовут функции, открывающие своё:")
        for h in hits:
            print("   ", h)
        print("   Правильно — передать текущее соединение аргументом.")
        return fails + 1
    print("1. Вторых соединений под первым нигде не открывают: OK")
    return fails


# ---------- поведение ----------

async def check_finish_researches(fails: int) -> int:
    fd, path = tempfile.mkstemp(prefix="my_rpg_check_", suffix=".db")
    os.close(fd)
    old_path = db.DB_PATH
    db.DB_PATH = path
    try:
        await db.init_db()
        now = int(time.time())
        code = SCIENCES[0].code
        # Исследование в схеме одно на игрока, поэтому созревших должно быть
        # несколько у РАЗНЫХ игроков — именно на втором завершении раньше
        # намертво вставало второе соединение.
        players = [900901, 900902, 900903]
        for vk_id in players:
            await db.create_player(vk_id, "Тест", "slovene")
        async with aiosqlite.connect(path) as conn:
            for vk_id in players:
                await conn.execute(
                    "INSERT OR REPLACE INTO researches (vk_id, code, ready_at) VALUES (?, ?, ?)",
                    (vk_id, code, now - 10),
                )
            await conn.commit()

        started = time.perf_counter()
        done = await db.finish_researches_due(now)
        elapsed = time.perf_counter() - started

        if len(done) != len(players):
            print("ПРОВАЛ: созрело {} исследований, а завершено {}".format(len(players), len(done)))
            fails += 1
        missing = [vk for vk in players if code not in await db.get_sciences(vk)]
        if missing:
            print("ПРОВАЛ: наука не записана игрокам:", missing)
            fails += 1
        async with aiosqlite.connect(path) as conn:
            cur = await conn.execute(
                "SELECT COUNT(*) FROM researches WHERE vk_id IN ({})".format(
                    ",".join("?" * len(players))),
                players,
            )
            left = (await cur.fetchone())[0]
        if left:
            print("ПРОВАЛ: завершённые исследования остались в очереди:", left)
            fails += 1
        # Раньше каждое следующее созревшее исследование стоило таймаут (5 с).
        # Порог 2 с уверенно отделяет «мгновенно» от «по пять секунд на штуку»,
        # но не ловит просто медленную машину.
        if elapsed >= 2.0:
            print("ПРОВАЛ: завершение заняло {:.1f} с — похоже на самоблокировку БД".format(elapsed))
            fails += 1
        if len(done) == len(players) and not missing and not left and elapsed < 2.0:
            print("2. Завершение {} исследований за {:.3f} с, без «database is locked»: OK".format(
                len(done), elapsed))
    finally:
        db.DB_PATH = old_path
        for suffix in ("", "-wal", "-shm"):
            try:
                os.remove(path + suffix)
            except OSError:
                pass
    return fails


async def main_async() -> int:
    fails = check_no_nesting(0)
    try:
        fails = await check_finish_researches(fails)
    except Exception as exc:  # noqa: BLE001 — любую ошибку показываем как провал
        print("ПРОВАЛ: завершение исследований упало:", type(exc).__name__, exc)
        fails += 1
    print("Итог: {} провалов".format(fails))
    return fails


if __name__ == "__main__":
    sys.exit(1 if asyncio.run(main_async()) else 0)
