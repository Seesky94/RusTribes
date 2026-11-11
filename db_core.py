"""Ядро соединений с БД: путь, пул aiosqlite и контекст _session.

Вынесено из db_queries.py, чтобы запросы не несли на себе соединение.
db.py остаётся фасадом: путь живёт в db.DB_PATH, а оба модуля читают его в момент вызова.
"""
import logging
from contextlib import asynccontextmanager

import aiosqlite

log = logging.getLogger("game")


def _path() -> str:
    """Актуальный путь к БД: читаем из фасада db (его правят тесты)."""
    import db
    return db.DB_PATH


# Свободные соединения: путь БД -> список. Раньше каждый запрос открывал своё
# соединение (а у aiosqlite каждое — ещё и свой поток), и это съедало всё время:
# один тик игрока — около сорока запросов, то есть полторы-две сотни миллисекунд
# только на подъём соединений. Теперь соединение берётся из пула и возвращается
# в него, а живой бот на этом же выигрывает не только в тестах.
#
# Три правила, на которых держится смысл:
#   * соединение достаётся ИСКЛЮЧИТЕЛЬНО одному вызывающему — пока оно в руках,
#     его никто не получит; поэтому две задачи не мешают друг другу, как и раньше,
#     когда у каждой было своё;
#   * перед выдачей состояние приводится к исходному (row_factory и
#     isolation_level), иначе рецепт автокоммита одного места уехал бы в другое;
#   * перед возвратом — откат: незакоммиченное не должно достаться следующему.
#     Раньше этим занималось закрытие соединения.
#
# И два решения, без которых переиспользование не работает:
#   * соединение создаётся с check_same_thread=False — иначе свойства соединения
#     нельзя было бы вернуть в исходное состояние из потока событий (sqlite3
#     ругается), а весь обмен идёт через рабочий поток aiosqlite, так что
#     пересечения потоков тут нет;
#   * рабочий поток соединения помечается демоническим. Обычные потоки Python
#     останавливаются ДО вызова atexit, поэтому убрать соединения на выходе из
#     процесса невозможно в принципе: уборка просто не наступит, а процесс
#     зависнет намертво. Демонический поток на завершении не ждут — закрывать
#     остаётся живому: боту на остановке, тесту в финале (close_sessions).
_SESSIONS: dict = {}
_SESSION_MAX = 4      # сколько соединений держим на одну базу про запас


async def _open(path: str, isolation_level=None):
    """Новое соединение, рабочий поток которого не удержит процесс на выходе."""
    conn = aiosqlite.connect(path, isolation_level=isolation_level,
                             check_same_thread=False)
    conn._thread.daemon = True     # поток ещё не запущен — флаг успеет зацепить
    return await conn


async def _drop(conn) -> None:
    """Закрыть соединение, не поднимая шум, если оно уже мертво."""
    try:
        await conn.close()
    except Exception:       # соединение уже не отвечает, а мешать этому нечем
        pass


@asynccontextmanager
async def _session(isolation_level: str | None = ""):
    """Соединение к БД из пула вместо нового на каждый запрос.

    `isolation_level` — как у sqlite3: пустая строка это обычный отложенный
    транзакционный режим, и именно он стоит по умолчанию (иначе `rollback()`
    внутри покупки лота перестал бы отменять забор товара). `None` — автокоммит,
    его просят те места, что коммитят каждый запрос отдельно.
    """
    path = _path()
    conn = None
    pool = _SESSIONS.get(path)
    while pool:
        candidate = pool.pop()
        try:
            await candidate.execute("SELECT 1")
        except Exception:   # файл базы мог исчезнуть (тест, уборка) — берём другой
            await _drop(candidate)
            continue
        conn = candidate
        break
    if conn is None:
        conn = await _open(path, isolation_level)
    conn.row_factory = None
    conn.isolation_level = isolation_level
    await conn.execute("PRAGMA foreign_keys=ON")
    try:
        yield conn
    finally:
        # Откат обязателен и должен случиться ДО любого выхода: незакоммиченное
        # не должно достаться следующему, кому соединение достанется. `return`
        # внутри `finally` здесь не годится — он съел бы исключение тела.
        broken = False
        try:
            await conn.rollback()
        except Exception:
            broken = True
        if not broken:
            pool = _SESSIONS.setdefault(path, [])
            if len(pool) >= _SESSION_MAX:
                broken = True
            else:
                pool.append(conn)
        if broken:
            await _drop(conn)


async def close_sessions() -> None:
    """Закрыть всё, что осталось в пуле.

    Зовёт бот на остановке (main.py) и тесты в финале: держать открытыми
    файлы своей временной базы незачем.
    """
    pools = list(_SESSIONS.values())
    _SESSIONS.clear()
    for pool in pools:
        for conn in pool:
            await _drop(conn)
