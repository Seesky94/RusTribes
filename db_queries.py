"""Запросы к БД: чтение и обновление данных игроков, войск, владений,
походов, рынка, братчин, кургана и т.д.
Отделено от схемы (db_schema); db.py остаётся фасадом."""
import json
import logging
import random
import time
from contextlib import asynccontextmanager
from typing import Optional

import aiosqlite

log = logging.getLogger("game")

from game.nations import START_RESOURCES
from game.buildings import BUILDINGS
# Срок ранения витязя — одна константа на всю игру (раньше в этой функции
# стоял тот же срок числом, а `heroes.WOUND_SECONDS` никто не читал).
from game.heroes import wound_seconds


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


def _default_levels() -> dict:
    levels = {b.code: {"level": 0, "target_level": None, "ready_at": None} for b in BUILDINGS}
    levels["gorodishe"]["level"] = 1
    levels["izby"]["level"] = 1
    return levels


async def degrade_random_building(vk_id: int) -> tuple | None:
    """Сносит 1 уровень случайного здания (кроме Городища). Возвращает (код, новый уровень).

    Строка берётся заявкой (`WHERE level >= 1`): раньше уровень читался
    отдельно, а снимался без проверки, поэтому два события разом могли снести
    одно здание дважды и увести уровень в минус.
    """
    levels = await get_levels(vk_id)
    candidates = [
        code for code, d in levels.items()
        if code != "gorodishe" and d["level"] >= 1 and d.get("ready_at") is None
    ]
    if not candidates:
        return None
    random.shuffle(candidates)
    async with _session() as db:
        for code in candidates:
            cur = await db.execute(
                "UPDATE buildings SET level = level - 1"
                " WHERE vk_id = ? AND code = ? AND level >= 1 AND ready_at IS NULL"
                " RETURNING level",
                (vk_id, code),
            )
            row = await cur.fetchone()
            if row is None:
                # Эту уже сняли под нами — берём следующую, а не долбим ту же.
                continue
            await db.commit()
            return code, int(row[0])
        await db.rollback()
    return None


async def get_notify_mute(vk_id: int) -> int:
    """До какого времени VK не принимает сообщения этому игроку (0 — принимает)."""
    async with _session() as db:
        cur = await db.execute("SELECT until FROM notify_mutes WHERE vk_id = ?", (vk_id,))
        row = await cur.fetchone()
    return int(row[0]) if row else 0


async def set_notify_mute(vk_id: int, until: int, note: str = "") -> None:
    """Запомнить отказ VK: пока срок не истёк, в чат этому игроку не пишем."""
    async with _session() as db:
        await db.execute(
            "INSERT INTO notify_mutes (vk_id, until, note) VALUES (?, ?, ?)"
            " ON CONFLICT(vk_id) DO UPDATE SET until = excluded.until, note = excluded.note",
            (vk_id, int(until), (note or "")[:200]),
        )
        await db.commit()


async def clear_notify_mute(vk_id: int) -> bool:
    """Игрок написал сам: снимаем молчание, чтобы бот попробовал снова."""
    async with _session() as db:
        cur = await db.execute("DELETE FROM notify_mutes WHERE vk_id = ?", (vk_id,))
        await db.commit()
        return bool(cur.rowcount)


async def purge_expired_notify_mutes(now: int) -> int:
    """Убирает истёкшее молчание, чтобы таблица не росла без надобности."""
    async with _session() as db:
        cur = await db.execute("DELETE FROM notify_mutes WHERE until <= ?", (int(now),))
        await db.commit()
        return cur.rowcount or 0


async def add_notification(vk_id: int, text: str) -> int:
    async with _session() as db:
        cur = await db.execute(
            "INSERT INTO notifications (vk_id, text, created_at) VALUES (?, ?, ?)",
            (vk_id, text, int(time.time())),
        )
        await db.execute(
            "DELETE FROM notifications WHERE vk_id = ? AND id NOT IN "
            "(SELECT id FROM notifications WHERE vk_id = ? ORDER BY id DESC LIMIT 100)",
            (vk_id, vk_id),
        )
        await db.commit()
        return cur.lastrowid


async def get_notifications(vk_id: int, limit: int = 20) -> list:
    limit = max(1, min(limit, 100))
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT * FROM notifications WHERE vk_id = ? ORDER BY id DESC LIMIT ?",
            (vk_id, limit),
        )
        return [dict(row) for row in await cur.fetchall()]


async def mark_notifications_read(vk_id: int) -> None:
    async with _session() as db:
        await db.execute("UPDATE notifications SET is_read = 1 WHERE vk_id = ?", (vk_id,))
        await db.commit()


async def unread_notifications_count(vk_id: int) -> int:
    async with _session() as db:
        cur = await db.execute(
            "SELECT COUNT(*) FROM notifications WHERE vk_id = ? AND is_read = 0", (vk_id,)
        )
        return (await cur.fetchone())[0]


async def clear_notifications(vk_id: int) -> None:
    """Очищает известия (уведомления) игрока."""
    async with _session() as db:
        await db.execute("DELETE FROM notifications WHERE vk_id = ?", (vk_id,))
        await db.commit()


async def clear_history(vk_id: int) -> None:
    """Очищает летопись (записи о боях, походах и экспедициях) игрока."""
    async with _session() as db:
        await db.execute("DELETE FROM battle_history WHERE vk_id = ?", (vk_id,))
        await db.commit()


async def add_history(vk_id: int, kind: str, icon: str, title: str, result: str = "",
                      full: str = "") -> int:
    """Запись в летопись боёв и походов игрока. Возвращает id записи.

    full — полный текст отчёта (показывается в «Вестях» и по кнопке
    «📜 Полный отчёт» из уведомления); result — краткое резюме.
    """
    async with _session() as db:
        cur = await db.execute(
            "INSERT INTO battle_history (vk_id, kind, icon, title, result, full_text, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            (vk_id, kind, icon, title, result, full, int(time.time())),
        )
        await db.execute(
            "DELETE FROM battle_history WHERE vk_id = ? AND id NOT IN "
            "(SELECT id FROM battle_history WHERE vk_id = ? ORDER BY id DESC LIMIT 50)",
            (vk_id, vk_id),
        )
        await db.commit()
        return cur.lastrowid


async def get_history(vk_id: int, limit: int = 25) -> list:
    """Последние записи летописи: [{kind, icon, title, result, full_text, created_at}]."""
    limit = max(1, min(limit, 50))
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT * FROM battle_history WHERE vk_id = ? ORDER BY id DESC LIMIT ?",
            (vk_id, limit),
        )
        return [dict(row) for row in await cur.fetchall()]


async def get_history_entry(entry_id: int, vk_id: int) -> dict | None:
    """Одна запись летописи по id (только своя)."""
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT * FROM battle_history WHERE id = ? AND vk_id = ?",
            (entry_id, vk_id),
        )
        row = await cur.fetchone()
        return dict(row) if row else None


async def get_player(vk_id: int):
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM players WHERE vk_id = ?", (vk_id,))
        return await cur.fetchone()


async def _city_cell_problem(conn, vk_id: int, x: int, y: int) -> str | None:
    """Почему клетку нельзя занять городом; вызывается под BEGIN IMMEDIATE."""
    from game import worldmap

    x, y = int(x), int(y)
    if not (0 <= x < worldmap.SIZE and 0 <= y < worldmap.SIZE) \
            or worldmap.is_special_cell(x, y):
        return "invalid"
    checks = (
        ("city", "SELECT 1 FROM players WHERE map_x = ? AND map_y = ? AND vk_id != ? LIMIT 1",
         (x, y, int(vk_id))),
        ("estate", "SELECT 1 FROM estates WHERE x = ? AND y = ? "
         "AND (expires_at IS NULL OR expires_at > ?) LIMIT 1",
         (x, y, int(time.time()))),
        ("camp", "SELECT 1 FROM camps WHERE x = ? AND y = ? LIMIT 1", (x, y)),
        ("keep", "SELECT 1 FROM clan_keeps WHERE x = ? AND y = ? LIMIT 1", (x, y)),
    )
    for reason, sql, params in checks:
        if await (await conn.execute(sql, params)).fetchone():
            return reason
    return None


async def create_player(vk_id: int, name: str, nation: str,
                        x: int | None = None, y: int | None = None) -> bool:
    """Создаёт игрока; координаты при передаче занимают клетку атомарно.

    False означает, что клетка уже занята/недопустима. Игрок и его стартовые
    данные тогда не создаются, чтобы повторный выбор места не оставил пол-аккаунта.
    """
    if (x is None) != (y is None):
        raise ValueError("x и y нужно передавать вместе")
    res = START_RESOURCES
    now = int(time.time())
    async with _session() as db:
        if x is not None:
            await db.execute("BEGIN IMMEDIATE")
            problem = await _city_cell_problem(db, vk_id, x, y)
            if problem:
                await db.rollback()
                return False
        await db.execute(
            "INSERT INTO players (vk_id, name, nation, gold, wood, grain, stone, iron, silver,"
            " last_tick, city_name, menu, science_points, map_x, map_y)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (vk_id, name, nation, res["gold"], res["wood"], res["grain"],
             res["stone"], res["iron"], res["silver"], now, "Новое городище", "main",
             __import__("game.nations", fromlist=["START_SCIENCE"]).START_SCIENCE,
             x, y),
        )
        # Первое случайное событие — через 30–60 минут после старта.
        await db.execute(
            "INSERT OR IGNORE INTO event_log (vk_id, next_at) VALUES (?, ?)",
            (vk_id, now + random.randint(1800, 3600)),
        )
        for code, data in _default_levels().items():
            await db.execute(
                "INSERT INTO buildings (vk_id, code, level, target_level, ready_at)"
                " VALUES (?, ?, ?, ?, ?)",
                (vk_id, code, data["level"], data["target_level"], data["ready_at"]),
            )
        for slot, cnt in __import__("game.nations", fromlist=["STARTER_ARMY"]).STARTER_ARMY.items():
            await db.execute(
                "INSERT INTO armies (vk_id, slot, count) VALUES (?, ?, ?)",
                (vk_id, slot, cnt),
            )
        await db.commit()
    return True


async def claim_city_coords(vk_id: int, x: int, y: int,
                            silver_cost: int = 0) -> str:
    """Атомарно занимает свободную клетку и при необходимости списывает серебро.

    Результат: ``ok``, ``city``, ``estate``, ``camp``, ``keep``, ``invalid``,
    ``poor`` или ``missing``.
    Проверка и запись идут под одной SQLite write-lock, так что два игрока,
    выбравшие клетку одновременно, не могут оба получить её.
    """
    x, y = int(x), int(y)
    silver_cost = max(0, int(silver_cost))
    async with _session() as db:
        await db.execute("BEGIN IMMEDIATE")
        try:
            problem = await _city_cell_problem(db, vk_id, x, y)
            if problem:
                await db.rollback()
                return problem
            if silver_cost:
                cur = await db.execute(
                    "UPDATE players SET silver = silver - ?"
                    " WHERE vk_id = ? AND silver >= ?",
                    (silver_cost, int(vk_id), silver_cost),
                )
                if cur.rowcount == 0:
                    await db.rollback()
                    return "poor"
            cur = await db.execute(
                "UPDATE players SET map_x = ?, map_y = ? WHERE vk_id = ?",
                (x, y, int(vk_id)),
            )
            if cur.rowcount == 0:
                await db.rollback()
                return "missing"
            await db.commit()
        except Exception:
            await db.rollback()
            raise
    if silver_cost:
        await log_res(int(vk_id), "city", {"silver": -silver_cost}, "перенос городища")
    return "ok"


async def get_levels(vk_id: int) -> dict:
    """{code: {'level': int, 'target_level': int|None, 'ready_at': int|None}}"""
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT code, level, target_level, ready_at FROM buildings WHERE vk_id = ?",
            (vk_id,),
        )
        rows = {r["code"]: dict(r) for r in await cur.fetchall()}
    for code, data in _default_levels().items():
        rows.setdefault(code, data)
    return rows


async def start_construction(vk_id: int, code: str, target_level: int, ready_at: int) -> bool:
    """Ставит стройку заявкой. False — здание уже строится (или строилось).

    UPSERT с условием: строка берётся только если у неё нет ни стройки, ни
    цели. Игрока ведут два пути — кнопка «Улучшить» и короткая команда, —
    и раньше второе нажатие оплачивало стройку ещё раз, а срок первой молча
    затирало. Теперь заявки две, а стройка одна: проигравший получает отказ.
    """
    async with _session() as db:
        cur = await db.execute(
            "INSERT INTO buildings (vk_id, code, level, target_level, ready_at)"
            " VALUES (?, ?, 0, ?, ?)"
            " ON CONFLICT(vk_id, code) DO UPDATE SET target_level = ?, ready_at = ?"
            " WHERE buildings.target_level IS NULL AND buildings.ready_at IS NULL",
            (vk_id, code, target_level, ready_at, target_level, ready_at),
        )
        await db.commit()
        return cur.rowcount > 0


async def release_construction(vk_id: int, code: str) -> None:
    """Отпускает заявку на стройку, если ресурсы за неё не дошли.

    Стройка ставится заявкой ДО списания: не хватило казны — заявку снимаем,
    иначе здание осталось бы «в стройке», за которую никто не платил.
    Строка без уровня и цели просто уходит, чтобы не оставлять пустышку.
    """
    async with _session() as db:
        await db.execute(
            "UPDATE buildings SET target_level = NULL, ready_at = NULL"
            " WHERE vk_id = ? AND code = ?",
            (vk_id, code),
        )
        await db.execute(
            "DELETE FROM buildings WHERE vk_id = ? AND code = ? AND level = 0",
            (vk_id, code),
        )
        await db.commit()


async def finish_constructions(vk_id: int, now: int) -> list:
    """Завершает все постройки со истёкшим сроком. Возвращает список кодов.

    Строка берётся заявкой (`UPDATE … RETURNING`): игрока ведут два пути —
    ленивый тик на каждое сообщение (`game/tick`) и сам экран стройки
    (`screens/construction`), — и раньше оба успевали прочитать одну постройку,
    а потом доложить о ней дважды.
    """
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "UPDATE buildings SET level = target_level, target_level = NULL, ready_at = NULL"
            " WHERE vk_id = ? AND ready_at IS NOT NULL AND ready_at <= ?"
            " RETURNING code",
            (vk_id, now),
        )
        done = [r["code"] for r in await cur.fetchall()]
        await db.commit()
    return done


async def log_res(vk_id: int, kind: str, changes: dict, note: str = "",
                  merge_sec: int = 0) -> None:
    """Движение ресурсов игрока в журнал: + нашли, − ушло.

    Журнал не должен решать судьбу игры: если запись не удалась (база занята),
    игрок всё равно получает своё — в лог уходит предупреждение, а не исключение.
    ``merge_sec`` — сколько секунд дописывать в последнюю строку того же вида:
    жалование капает каждым тиком, и строка на тик — это флуд, а не след.
    """
    items = [(r, int(v)) for r, v in (changes or {}).items() if int(v or 0)]
    if not items:
        return
    now = int(time.time())
    try:
        async with _session() as db:
            for res, amount in items:
                if merge_sec:
                    cur = await db.execute(
                        "SELECT id, ts FROM res_log WHERE vk_id = ? AND kind = ?"
                        " AND resource = ? ORDER BY id DESC LIMIT 1",
                        (vk_id, kind, res))
                    row = await cur.fetchone()
                    if row is not None and now - int(row[1]) <= merge_sec:
                        await db.execute(
                            "UPDATE res_log SET amount = amount + ?, ts = ?,"
                            " note = ? WHERE id = ?",
                            (amount, now, note or None, int(row[0])))
                        continue
                await db.execute(
                    "INSERT INTO res_log (vk_id, ts, kind, resource, amount, note)"
                    " VALUES (?, ?, ?, ?, ?, ?)",
                    (vk_id, now, kind, res, amount, note or None))
            await db.commit()
    except Exception as exc:  # журнал — свидетель, а не распорядитель
        log.warning("res_log: не записал %s игроку %s: %s", kind, vk_id, exc)


async def get_res_log(vk_id: int, limit: int = 10, offset: int = 0) -> list:
    """Движения игрока (новые первыми) — страница журнала или след за записью."""
    sql = ("SELECT id, ts, kind, resource, amount, note, refunded"
           " FROM res_log WHERE vk_id = ? ORDER BY id DESC LIMIT ?")
    params: list = [vk_id, int(limit)]
    if offset:
        sql += " OFFSET ?"
        params.append(int(offset))
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(sql, params)
        return [dict(r) for r in await cur.fetchall()]


async def count_res_log(vk_id: int) -> int:
    async with _session() as db:
        cur = await db.execute("SELECT COUNT(*) FROM res_log WHERE vk_id = ?", (vk_id,))
        row = await cur.fetchone()
        return int(row[0] or 0) if row else 0


async def count_res_log_older(cutoff: int) -> int:
    """Сколько записей журнала старше границы — для плана уборки."""
    async with _session() as db:
        cur = await db.execute("SELECT COUNT(*) FROM res_log WHERE ts < ?",
                              (int(cutoff),))
        row = await cur.fetchone()
        return int(row[0] or 0) if row else 0


async def prune_res_log(cutoff: int) -> int:
    """Убрать старые записи журнала (возраст решает уборщик, а не память)."""
    async with _session() as db:
        cur = await db.execute("DELETE FROM res_log WHERE ts < ?", (int(cutoff),))
        await db.commit()
        return cur.rowcount


async def res_log_row(entry_id: int):
    """Одна запись журнала — для разбора и возврата по ней (None — нет такой)."""
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM res_log WHERE id = ?", (int(entry_id),))
        row = await cur.fetchone()
        return dict(row) if row else None


async def refund_res_log(entry_id: int) -> dict:
    """Возврат по записи журнала: что ушло — вернётся, что пришло — уйдёт.

    Отметка `refunded` ставится заявкой (`UPDATE … WHERE refunded = 0`): по
    одной и той же записи возврат проходит ровно раз, сколько бы раз её ни
    открыли. Сам возврат тоже ложится в журнал (вид `refund`) — след остаётся,
    и видно, кто когда что вернул. Возврат уважает потолок амбаров: что не
    влезло, то в остатке, и об этом игроку говорят прямо.
    """
    row = await res_log_row(entry_id)
    if row is None:
        return {"ok": False, "why": "Записи с таким номером нет."}
    if row["kind"] == "refund":
        return {"ok": False, "why": "Эта запись сама о возврате.", "row": row}
    async with _session() as db:
        claim = await db.execute(
            "UPDATE res_log SET refunded = 1 WHERE id = ? AND refunded = 0",
            (int(entry_id),))
        await db.commit()
        if claim.rowcount == 0:
            return {"ok": False, "why": "По этой записи уже возвращали.", "row": row}
    vk_id, resource = int(row["vk_id"]), row["resource"]
    amount = int(row["amount"])
    note = "возврат по записи #{}".format(int(entry_id))
    left = {}
    try:
        if amount > 0:
            # Это была находка — забираем назад ровно то, что ещё цело: больше,
            # чем у игрока есть, не снять, и об этом надо сказать владельцу.
            player = await get_player(vk_id)
            have = int(dict(player).get(resource, 0) or 0) if player else 0
            take = min(amount, have)
            if take > 0:
                await deduct_resources(vk_id, {resource: take}, kind="refund",
                                       note=note)
            if amount > take:
                left = {resource: amount - take}
        else:
            left = await apply_loot(vk_id, {resource: -amount}, kind="refund",
                                    note=note)
    except Exception:
        # Не вернули — снимаем отметку, чтобы запись не осталась «возвращённой».
        async with _session() as db:
            await db.execute("UPDATE res_log SET refunded = 0 WHERE id = ?",
                             (int(entry_id),))
            await db.commit()
        raise
    return {"ok": True, "row": row, "left": left}


async def spend_resources(vk_id: int, costs: dict, kind: str = "spend",
                          note: str = "") -> bool:
    if not costs:
        return True
    sets = ", ".join(f"{res} = {res} - ?" for res in costs)
    where = " AND ".join(f"{res} >= ?" for res in costs)
    params = [*costs.values(), vk_id, *costs.values()]
    async with _session() as db:
        cur = await db.execute(
            f"UPDATE players SET {sets} WHERE vk_id = ? AND {where}", params
        )
        await db.commit()
        paid = cur.rowcount > 0
    if paid:
        await log_res(vk_id, kind, {r: -int(v) for r, v in costs.items()}, note)
    return paid


async def save_resources(vk_id: int, res: dict, frac: dict | None = None,
                        moves: dict | None = None, kind: str = "tick",
                        note: str = "", loyalty: float | None = None) -> None:
    """Сохранить ресурсы игрока (и дробные остатки, если переданы).

    ``moves`` — насколько изменился каждый ресурс за этот проход: тик считает
    добычу и жалование сам, и только он знает разницу. Считать её здесь было
    бы вторым чтением базы на каждое действие игрока.

    ``loyalty`` — верность рати (`game/loyalty.py`): в ресурсы её не кладём,
    иначе она попала бы в журнал движений как добро.
    """
    import json
    keys = list(res.keys())
    sets = ", ".join(f"{k} = ?" for k in keys)
    values = list(res.values())
    if "silver" in res:
        # Счётчик добытого серебра растёт на прирост остатка: сюда пишет тик
        # владений, а приход из боёв и событий идёт через apply_loot.
        # SQLite считает выражение по СТАРОМУ значению строки, поэтому
        # разница берётся до обновления, а трата счётчик не трогает.
        sets += ", silver_earned = silver_earned + max(0, ? - silver)"
        values.append(res["silver"])
    # Фракционный остаток (res_frac) хранится JSON-строкой, чтобы добыча
    # меньше 1 единицы за тик не терялась на int().
    if frac is not None:
        values.append(json.dumps(frac, ensure_ascii=False))
        sets += ", res_frac = ?"
    if loyalty is not None:
        values.append(float(loyalty))
        sets += ", loyalty = ?"
    async with _session() as db:
        await db.execute(
            f"UPDATE players SET {sets}, last_tick = ? WHERE vk_id = ?",
            [*values, int(time.time()), vk_id],
        )
        await db.commit()
    if moves:
        import config as _cfg
        await log_res(vk_id, kind, moves, note, merge_sec=_cfg.RES_LOG_TICK_MERGE_SEC)


async def get_army(vk_id: int) -> dict:
    async with _session() as db:
        cur = await db.execute(
            "SELECT slot, count FROM armies WHERE vk_id = ? AND count > 0", (vk_id,)
        )
        return {row[0]: row[1] for row in await cur.fetchall()}


async def get_all_armies() -> dict:
    """Армии всех игроков сразу: {vk_id: {slot: count}} (только count > 0)."""
    async with _session() as db:
        cur = await db.execute(
            "SELECT vk_id, slot, count FROM armies WHERE count > 0"
        )
        out: dict = {}
        for vk_id, slot, count in await cur.fetchall():
            out.setdefault(int(vk_id), {})[slot] = count
        return out


async def add_army(vk_id: int, slot: str, delta: int) -> None:
    from game.units import UNIT_BY_CODE
    # Юнит мог быть удалён из игры (например, «Уникальное войско»). 
    # Такие слоты не создаём и не возвращаем, чтобы старые данные не ломали тики.
    if slot not in UNIT_BY_CODE:
        return
    async with _session() as db:
        await db.execute(
            "INSERT INTO armies (vk_id, slot, count) VALUES (?, ?, MAX(0, ?))"
            " ON CONFLICT(vk_id, slot) DO UPDATE SET count = MAX(0, count + ?)",
            (vk_id, slot, delta, delta),
        )
        await db.commit()


async def add_army_multi(vk_id: int, deltas: dict) -> None:
    """Меняет несколько родов войск одной транзакцией (списать/вернуть отряд)."""
    from game.units import UNIT_BY_CODE
    clean = {s: int(d) for s, d in (deltas or {}).items() if s in UNIT_BY_CODE and d}
    if not clean:
        return
    async with _session() as db:
        for slot, delta in clean.items():
            await db.execute(
                "INSERT INTO armies (vk_id, slot, count) VALUES (?, ?, MAX(0, ?))"
                " ON CONFLICT(vk_id, slot) DO UPDATE SET count = MAX(0, count + ?)",
                (vk_id, slot, delta, delta),
            )
        await db.commit()


async def set_army(vk_id: int, army: dict) -> None:
    async with _session() as db:
        await db.execute("DELETE FROM armies WHERE vk_id = ?", (vk_id,))
        for slot, count in army.items():
            if count > 0:
                await db.execute(
                    "INSERT INTO armies (vk_id, slot, count) VALUES (?, ?, ?)",
                    (vk_id, slot, count),
                )
        await db.commit()


async def get_training(vk_id: int):
    """Самый ранний активный найм (для обратной совместимости)."""
    rows = await get_trainings(vk_id)
    return rows[0] if rows else None


async def get_trainings(vk_id: int) -> list:
    """Все активные наймы игрока, по порядку готовности."""
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT * FROM trainings WHERE vk_id = ? ORDER BY ready_at", (vk_id,))
        rows = await cur.fetchall()
        return [dict(r) for r in rows]


async def count_active_trainings(vk_id: int) -> int:
    async with _session() as db:
        cur = await db.execute(
            "SELECT COUNT(*) AS c FROM trainings WHERE vk_id = ?", (vk_id,))
        row = await cur.fetchone()
        return int(row[0])


async def start_training(vk_id: int, slot: str, count: int, ready_at: int,
                         limit: int | None = None) -> bool:
    """Начинает найм. При заданном `limit` очередь берётся заявкой.

    Число занятых очередей и вставка — под одним замком (`BEGIN IMMEDIATE`):
    раньше лимит читался отдельным запросом, а очередь вставлялась после
    списания ресурсов, поэтому два нажатия разом открывали очередей больше,
    чем даёт «Войсковая выучка». Без `limit` — прежнее поведение (служебные
    пути и проверки).
    """
    if limit is None:
        async with _session() as db:
            await db.execute(
                "INSERT INTO trainings (vk_id, slot, count, ready_at) VALUES (?, ?, ?, ?)",
                (vk_id, slot, count, ready_at),
            )
            await db.commit()
        return True
    async with _session(isolation_level=None) as db:
        await db.execute("BEGIN IMMEDIATE")
        try:
            cur = await db.execute(
                "SELECT COUNT(*) FROM trainings WHERE vk_id = ?", (vk_id,))
            if (await cur.fetchone())[0] >= limit:
                await db.execute("ROLLBACK")
                return False
            await db.execute(
                "INSERT INTO trainings (vk_id, slot, count, ready_at) VALUES (?, ?, ?, ?)",
                (vk_id, slot, count, ready_at),
            )
            await db.execute("COMMIT")
        except Exception:
            await db.execute("ROLLBACK")
            raise
    return True


async def finish_trainings_due(now: int) -> list:
    """Завершает все созревшие наймы. Возвращает [(vk_id, slot, count)].

    Найм забирается заявкой (`DELETE … RETURNING`), и войско начисляется
    только по забранной строке: два прохода задачника (или второй экземпляр
    бота) не выдадут один найм дважды.
    """
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "DELETE FROM trainings WHERE ready_at <= ?"
            " RETURNING vk_id, slot, count", (now,))
        rows = [dict(r) for r in await cur.fetchall()]
        for r in rows:
            await db.execute(
                "INSERT INTO armies (vk_id, slot, count) VALUES (?, ?, ?)"
                " ON CONFLICT(vk_id, slot) DO UPDATE SET count = count + ?",
                (r["vk_id"], r["slot"], r["count"], r["count"]),
            )
        await db.commit()
    return [(r["vk_id"], r["slot"], r["count"]) for r in rows]


async def finish_buildings_due(now: int) -> dict:
    """Глобальное завершение строек. Возвращает {vk_id: [codes]}.

    Заявка одна на строку (`UPDATE … RETURNING`): второй проход задачника
    вернёт пусто и не доложит об одной постройке дважды.
    """
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "UPDATE buildings SET level = target_level, target_level = NULL, ready_at = NULL"
            " WHERE ready_at IS NOT NULL AND ready_at <= ?"
            " RETURNING vk_id, code",
            (now,),
        )
        result = {}
        for r in await cur.fetchall():
            result.setdefault(r["vk_id"], []).append(r["code"])
        await db.commit()
    return result


async def set_city_name(vk_id: int, name: str) -> None:
    async with _session() as db:
        await db.execute("UPDATE players SET city_name = ? WHERE vk_id = ?", (name, vk_id))
        await db.commit()


async def set_player_name(vk_id: int, name: str) -> None:
    """Игровой ник (players.name) — отдельно от названия городища."""
    async with _session() as db:
        await db.execute("UPDATE players SET name = ? WHERE vk_id = ?", (name, vk_id))
        await db.commit()


async def name_taken(name: str, exclude_vk: int = 0) -> bool:
    """Занят ли ник другим игроком. Сравниваем в Python: SQLite не умеет
    lower() для кириллицы, а на «волк» и «Волк» это один и тот же игрок."""
    clean = " ".join((name or "").split()).casefold()
    if not clean:
        return False
    async with _session() as db:
        cur = await db.execute("SELECT name FROM players WHERE vk_id != ?", (int(exclude_vk),))
        for row in await cur.fetchall():
            if " ".join((row[0] or "").split()).casefold() == clean:
                return True
    return False


async def set_menu(vk_id: int, menu: str) -> None:
    async with _session() as db:
        await db.execute("UPDATE players SET menu = ? WHERE vk_id = ?", (menu, vk_id))
        await db.commit()


async def get_sciences(vk_id: int) -> set:
    async with _session() as db:
        cur = await db.execute("SELECT code FROM sciences WHERE vk_id = ?", (vk_id,))
        return {row[0] for row in await cur.fetchall()}


async def learn_science(vk_id: int, code: str) -> None:
    async with _session() as db:
        await db.execute("INSERT OR IGNORE INTO sciences (vk_id, code) VALUES (?, ?)", (vk_id, code))
        await db.commit()


async def get_research(vk_id: int):
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM researches WHERE vk_id = ?", (vk_id,))
        row = await cur.fetchone()
        return dict(row) if row else None


# Очередь исследования одна на игрока: заявка её занимает, но не переписывает.
_TAKE_RESEARCH = (
    "INSERT INTO researches (vk_id, code, ready_at) VALUES (?, ?, ?)"
    " ON CONFLICT(vk_id) DO NOTHING RETURNING vk_id"
)


async def start_research(vk_id: int, code: str, ready_at: int) -> bool:
    """Ставит исследование напрямую, мимо оплаты (пересев базы, тесты).

    Вернулось False — очередь у игрока уже занята: заявка не переписывает
    идущее исследование. Боевой путь — `begin_research`, там же и оплата.
    """
    async with _session() as db:
        cur = await db.execute(_TAKE_RESEARCH, (int(vk_id), code, int(ready_at)))
        taken = await cur.fetchone() is not None
        await db.commit()
    return taken


async def begin_research(vk_id: int, code: str, sp: int, cost: dict | None,
                         ready_at: int) -> str:
    """Начало исследования одной заявкой: место в очереди, очки, добро.

    Исход: ``ok``, ``busy`` (очередь занята), ``learned`` (наука уже изучена),
    ``poor_points`` (не хватает очков науки), ``poor_resources`` (не хватает
    добра — очки возвращаются вместе с заявкой).

    Раньше экран сперва читал очередь, потом платил и только затем писал:
    два нажатия разом оплачивали две науки, а запись оставалась одна — очки
    и добро за вторую пропадали. Теперь платит тот, кто взял очередь,
    а проигравший гонку не платит вовсе.
    """
    from game.sciences import SCIENCE_BY_CODE

    vk_id = int(vk_id)
    sp = max(0, int(sp))
    cost = {res: int(v) for res, v in (cost or {}).items() if int(v)}
    async with _session() as db:
        await db.execute("BEGIN IMMEDIATE")
        try:
            cur = await db.execute(
                "SELECT 1 FROM sciences WHERE vk_id = ? AND code = ?", (vk_id, code))
            if await cur.fetchone() is not None:
                await db.rollback()
                return "learned"
            cur = await db.execute(_TAKE_RESEARCH, (vk_id, code, int(ready_at)))
            if await cur.fetchone() is None:
                await db.rollback()
                return "busy"
            if sp:
                cur = await db.execute(
                    "UPDATE players SET science_points = science_points - ?"
                    " WHERE vk_id = ? AND science_points >= ?",
                    (sp, vk_id, sp),
                )
                if cur.rowcount == 0:
                    await db.rollback()
                    return "poor_points"
            if cost:
                sets = ", ".join(f"{res} = {res} - ?" for res in cost)
                where = " AND ".join(f"{res} >= ?" for res in cost)
                cur = await db.execute(
                    f"UPDATE players SET {sets} WHERE vk_id = ? AND {where}",
                    [*cost.values(), vk_id, *cost.values()],
                )
                if cur.rowcount == 0:
                    await db.rollback()
                    return "poor_resources"
            await db.commit()
        except Exception:
            await db.rollback()
            raise
    if cost:
        sci = SCIENCE_BY_CODE.get(code)
        note = "изучение «{}»".format(sci.title) if sci else "исследование"
        await log_res(vk_id, "science", {res: -v for res, v in cost.items()}, note)
    return "ok"


async def finish_researches_due(now: int, vk_id: int | None = None) -> list:
    """Завершает созревшие исследования. Возвращает [(vk_id, code)].

    Исследование забирается заявкой (`DELETE … RETURNING`): его закрывают двое —
    задачник и ленивый тик игрока, — а награда выдаётся по возвращённому списку,
    так что дважды она не достанется.
    """
    out = []
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        if vk_id is not None:
            cur = await db.execute(
                "DELETE FROM researches WHERE ready_at <= ? AND vk_id = ?"
                " RETURNING vk_id, code", (now, vk_id))
        else:
            cur = await db.execute(
                "DELETE FROM researches WHERE ready_at <= ? RETURNING vk_id, code",
                (now,))
        rows = [dict(r) for r in await cur.fetchall()]
        for r in rows:
            # Науку пишем тем же соединением. Отдельный вызов learn_science
            # открывал второе соединение и упирался в блокировку записи,
            # которую держало это, — «database is locked» ровно через таймаут,
            # да ещё и стопорило на это время чужие свипы.
            await db.execute(
                "INSERT OR IGNORE INTO sciences (vk_id, code) VALUES (?, ?)",
                (r["vk_id"], r["code"]),
            )
            out.append((r["vk_id"], r["code"]))
        await db.commit()
    return out


async def get_expedition(vk_id: int):
    rows = await get_expeditions(vk_id)
    return rows[0] if rows else None


async def get_expeditions(vk_id: int) -> list:
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT rowid AS expedition_id, * FROM expeditions WHERE vk_id = ? ORDER BY rowid", (vk_id,))
        return [dict(r) for r in await cur.fetchall()]


async def start_expedition(vk_id: int, tier: int, ready_at: int, army: dict | None = None, x: int | None = None, y: int | None = None) -> bool:
    """Ставит экспедицию в очередь. False — на этот курган уже вышла рать
    (чужая или своя вторая).

    Курганы общие для всех игроков: холм достаётся тому, кто первым отправил
    отряд. Свою повторную атаку на тот же холм тоже запрещаем: сотня отрядов
    на одну насыпь ломает общий пулл.

    Заявка берётся одним `BEGIN IMMEDIATE` — проверкой и вставкой под замком
    записи. «Сначала SELECT, потом INSERT» двух нажатий не разводит: у каждого
    вызова своё соединение, и оба успевают прочитать пусто (на живом сервере
    так и уходили два отряда на одну насыпь). Под замком второй вызов
    дожидается первого и видит готовую строку.
    """
    army_json = json.dumps(army or {})
    async with _session(isolation_level=None) as db:
        await db.execute("BEGIN IMMEDIATE")
        try:
            if x is not None and y is not None:
                cur = await db.execute(
                    "SELECT 1 FROM expeditions WHERE x = ? AND y = ? LIMIT 1", (x, y))
                if await cur.fetchone():
                    await db.execute("ROLLBACK")
                    return False
            await db.execute(
                "INSERT INTO expeditions (vk_id, tier, ready_at, army_json, x, y)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                (vk_id, tier, ready_at, army_json, x, y),
            )
            await db.execute("COMMIT")
        except Exception:
            await db.execute("ROLLBACK")
            raise
    return True


async def finish_expeditions_due(now: int, vk_id: int | None = None) -> list:
    """Завершает созревшие экспедиции. Возвращает [(vk_id, tier)].

    Забирает миссии АТОМАРНО одним DELETE…RETURNING: этот finisher вызывается и
    экспедиционным фоновым задачником, и живым тиком игрока при каждом сообщении.
    Если разовьётся гонка (обе ветки обработают одну миссию), награду раздали бы
    дважды. Одиночный DELETE…RETURNING гарантирует, что миссию забирает ровно один
    вызов — параллельный вернёт пустоту и награду не применит.
    """
    out = []
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        if vk_id is not None:
            cur = await db.execute(
                "DELETE FROM expeditions WHERE rowid IN (SELECT rowid FROM expeditions"
                " WHERE ready_at <= ? AND vk_id = ?)"
                " RETURNING rowid AS expedition_rowid, *",
                (now, vk_id),
            )
        else:
            cur = await db.execute(
                "DELETE FROM expeditions WHERE rowid IN (SELECT rowid FROM expeditions"
                " WHERE ready_at <= ?)"
                " RETURNING rowid AS expedition_rowid, *",
                (now,),
            )
        rows = await cur.fetchall()
        for r in rows:
            # Старые базы могли быть созданы без id; rowid существует всегда.
            await db.execute(
                "UPDATE players SET expeditions_done = expeditions_done + 1 WHERE vk_id = ?",
                (r["vk_id"],),
            )
            out.append({"vk_id": r["vk_id"], "tier": r["tier"], "army": json.loads(r["army_json"] or '{}'), "x": r["x"], "y": r["y"], "id": r["expedition_rowid"]})
        await db.commit()
    return out


async def get_artefacts(vk_id: int) -> dict:
    async with _session() as db:
        cur = await db.execute(
            "SELECT code, count FROM artefacts WHERE vk_id = ? AND count > 0", (vk_id,)
        )
        return {row[0]: row[1] for row in await cur.fetchall()}


async def add_artefact(vk_id: int, code: str, delta: int = 1) -> None:
    async with _session() as db:
        await db.execute(
            "INSERT INTO artefacts (vk_id, code, count) VALUES (?, ?, ?)"
            " ON CONFLICT(vk_id, code) DO UPDATE SET count = count + ?",
            (vk_id, code, delta, delta),
        )
        await db.commit()


async def return_expedition_army(vk_id: int, army: dict, losses: dict) -> None:
    """Возвращает выживших из конкретной экспедиции, не затирая городскую армию."""
    async with _session() as db:
        for slot, sent in army.items():
            alive = max(0, int(sent) - int(losses.get(slot, 0)))
            if alive:
                await db.execute(
                    "INSERT INTO armies (vk_id, slot, count) VALUES (?, ?, ?) "
                    "ON CONFLICT(vk_id, slot) DO UPDATE SET count = count + excluded.count",
                    (vk_id, slot, alive),
                )
        await db.commit()


async def apply_expedition_rewards(vk_id: int, report: dict) -> dict:
    """Применяет добычу экспедиции к игроку (10% — в казну братчины).

    Возвращает свежего игрока.
    """
    res = dict(report.get("resources", {}))
    if report.get("silver"):
        res["silver"] = res.get("silver", 0) + report["silver"]
    tithe, left = await apply_robbery_loot(vk_id, res, kind="kurgan",
                                           note="курган раскопан")
    if tithe:
        report["tithe"] = tithe
    if left:
        report["overflow"] = left
    if report.get("obereg"):
        await add_artefact(vk_id, "obereg_rod")
    if report.get("artefact"):
        await add_artefact(vk_id, report["artefact"])
    # Потери применяются к составу экспедиции в tick/expedition_sweeper.
    # Здесь нельзя списывать их из текущей армии города: это уничтожало
    # войско, нанятое после отправки похода.
    return await get_player(vk_id)


async def get_market_orders(resource: str | None = None) -> list:
    from game.market import MARKET_ORDER_TTL_SEC
    min_created = int(time.time()) - MARKET_ORDER_TTL_SEC
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        if resource:
            cur = await db.execute(
                "SELECT * FROM market_orders WHERE remaining > 0 AND resource = ? AND created_at >= ? ORDER BY id",
                (resource, min_created),
            )
        else:
            cur = await db.execute(
                "SELECT * FROM market_orders WHERE remaining > 0 AND created_at >= ? ORDER BY id",
                (min_created,),
            )
        return [dict(row) for row in await cur.fetchall()]


async def create_market_order(vk_id: int, resource: str, amount: int, price: int) -> int:
    """Выставить лот: лимит лотов и списание товара — одной заявкой.

    Под замком (`BEGIN IMMEDIATE`) сверяется число лотов: два одновременных
    выставления не перешагнут `MARKET_MAX_LOTS`, и товар спишется ровно один раз.
    """
    import config as _cfg
    async with _session(isolation_level=None) as db:
        await db.execute("BEGIN IMMEDIATE")
        try:
            cur = await db.execute("SELECT COUNT(*) FROM market_orders WHERE seller_vk_id = ? AND remaining > 0", (vk_id,))
            row = await cur.fetchone()
            if (row[0] or 0) >= _cfg.MARKET_MAX_LOTS:
                await db.execute("ROLLBACK")
                return -1
            cur = await db.execute(f"UPDATE players SET {resource} = {resource} - ? WHERE vk_id = ? AND {resource} >= ?", (amount, vk_id, amount))
            if cur.rowcount == 0:
                await db.execute("ROLLBACK")
                return 0
            cur = await db.execute("INSERT INTO market_orders (seller_vk_id, resource, amount, remaining, price, created_at) VALUES (?, ?, ?, ?, ?, ?)", (vk_id, resource, amount, amount, price, int(time.time())))
            oid = cur.lastrowid
            await db.execute("UPDATE players SET market_trades = market_trades + 1 WHERE vk_id = ?", (vk_id,))
            await db.execute("COMMIT")
        except Exception:
            await db.execute("ROLLBACK")
            raise
    await log_res(vk_id, "market", {resource: -int(amount)}, "лот выставлен")
    return oid


async def get_market_order(order_id: int):
    """Получить лот рынка по ID."""
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM market_orders WHERE id = ?", (order_id,))
        row = await cur.fetchone()
        return dict(row) if row else None


async def cancel_market_order(seller_vk_id: int, order_id: int) -> None:
    """Продавец снимает свой лот с продажи: остаток возвращается в казну.

    Лот берётся заявкой (`UPDATE … WHERE remaining = ?`): сверка идёт по тому же
    числу, что прочитано, — два нажатия «снять» вернут остаток один раз, а не
    дважды, и уже разобранный лот не вернёт чужие покупки назад.
    """
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT resource, remaining FROM market_orders WHERE id = ? AND seller_vk_id = ?",
            (order_id, seller_vk_id),
        )
        order = await cur.fetchone()
        if order is None or order["remaining"] <= 0:
            return
        claim = await db.execute(
            "UPDATE market_orders SET remaining = 0 WHERE id = ? AND remaining = ?",
            (order_id, order["remaining"]),
        )
        if claim.rowcount == 0:
            await db.rollback()      # лот уже снят или разобран
            return
        await db.execute(
            "UPDATE players SET {} = {} + ? WHERE vk_id = ?".format(order["resource"], order["resource"]),
            (order["remaining"], seller_vk_id),
        )
        await db.commit()
    await log_res(seller_vk_id, "market", {order["resource"]: int(order["remaining"])},
                  "лот снят")


async def expire_market_orders(now: int | None = None) -> int:
    """Лоты, висящие дольше MARKET_ORDER_TTL_SEC, снимаются: остаток возвращается.

    Возвращает число смещённых лотов."""
    from game.market import MARKET_ORDER_TTL_SEC
    now = now or int(time.time())
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT id, seller_vk_id, resource, remaining FROM market_orders"
            " WHERE remaining > 0 AND created_at < ?", (now - MARKET_ORDER_TTL_SEC,)
        )
        rows = [dict(r) for r in await cur.fetchall()]
        expired = 0
        returned = []
        for order in rows:
            # Лот берётся заявкой: два прохода задачника вернут остаток один раз.
            claim = await db.execute(
                "UPDATE market_orders SET remaining = 0 WHERE id = ? AND remaining = ?",
                (order["id"], order["remaining"]),
            )
            if claim.rowcount == 0:
                continue
            await db.execute(
                "UPDATE players SET {} = {} + ? WHERE vk_id = ?".format(order["resource"], order["resource"]),
                (order["remaining"], order["seller_vk_id"]),
            )
            returned.append(order)
            expired += 1
        await db.commit()
    for order in returned:
        await log_res(int(order["seller_vk_id"]), "market",
                      {order["resource"]: int(order["remaining"])},
                      "лот истёк и снят")
    return expired


async def buy_market_order(buyer_vk_id: int, order_id: int, amount: int) -> tuple[bool, int, int]:
    """Покупка лота. Возвращает (успех, сумма_золота, seller_vk_id)."""
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        order = await (await db.execute("SELECT * FROM market_orders WHERE id = ? AND remaining > 0", (order_id,))).fetchone()
        if order is None or order["seller_vk_id"] == buyer_vk_id:
            return False, 0, 0
        seller_id = order["seller_vk_id"]
        amount = min(amount, order["remaining"])
        total = amount * order["price"]
        # Товар забираем заявкой ДО золота: два покупателя, нажавшие «купить»
        # разом, получат остаток лота по очереди, а не один и тот же товар дважды.
        claim = await db.execute(
            "UPDATE market_orders SET remaining = remaining - ? WHERE id = ? AND remaining >= ?",
            (amount, order_id, amount))
        if claim.rowcount == 0:
            await db.rollback()
            return False, 0, seller_id
        cur = await db.execute("UPDATE players SET gold = gold - ? WHERE vk_id = ? AND gold >= ?", (total, buyer_vk_id, total))
        if cur.rowcount == 0:
            await db.rollback()
            return False, 0, seller_id
        await db.execute("UPDATE players SET gold = gold + ? WHERE vk_id = ?", (total, seller_id))
        await db.execute(f"UPDATE players SET {order['resource']} = {order['resource']} + ? WHERE vk_id = ?", (amount, buyer_vk_id))
        await db.execute("UPDATE players SET market_trades = market_trades + 1 WHERE vk_id = ?", (buyer_vk_id,))
        await db.commit()
    await log_res(buyer_vk_id, "market",
                  {"gold": -int(total), order["resource"]: int(amount)},
                  "покупка на торгу")
    await log_res(seller_id, "market", {"gold": int(total)}, "продажа на торгу")
    return True, total, seller_id


async def get_science_owners(code: str) -> list:
    """Кто в мире изучил науку с таким кодом — vk_id списком.

    Нужно там, где наука одного игрока касается чужих дел (например «Мыто»
    смотрит на владельцев земли вдоль дороги, а не на всех игроков).
    """
    async with _session() as db:
        cur = await db.execute("SELECT vk_id FROM sciences WHERE code = ?", (code,))
        return [int(r[0]) for r in await cur.fetchall()]


async def get_estates(vk_id: int) -> list:
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM estates WHERE vk_id = ? AND (expires_at IS NULL OR expires_at > ?) ORDER BY id", (vk_id, int(time.time())))
        return [dict(r) for r in await cur.fetchall()]


async def add_estate(vk_id: int, estate_type: str, tier: int, x: int | None = None, y: int | None = None, expires_at: int | None = None) -> None:
    async with _session() as db:
        await db.execute(
            "INSERT INTO estates (vk_id, type, tier, x, y, expires_at) VALUES (?, ?, ?, ?, ?, ?)",
            (vk_id, estate_type, tier, x, y, expires_at or int(time.time()) + random.randint(7, 30) * 86400),
        )
        await db.commit()


async def remove_random_estate(vk_id: int) -> dict | None:
    """Разоряет одну обычную дачу игрока и возвращает её гарнизон домой.

    Соляной промысел не трогается. Случайный набег не должен стирать редкую
    добычу вместе с гарнизоном.
    Раньше запрос брал любое владение, а строку гарнизона удалял молча —
    войско исчезало без вести. Теперь выжившие возвращаются в город, и в
    возвращённом описании есть ``returned_army`` для вести игроку.
    """
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT * FROM estates WHERE vk_id = ?"
            " AND type NOT IN ('varnitsa', 'solyanaya_varnitsa')"
            " ORDER BY RANDOM() LIMIT 1", (vk_id,)
        )
        row = await cur.fetchone()
        if row is None:
            return None
        # Заявка на запись: второй проход задачи не разорит ту же дачу дважды
        # и не вернёт один и тот же гарнизон вторым рейсом.
        cur = await db.execute(
            "DELETE FROM estates WHERE id = ? AND vk_id = ?"
            " AND type NOT IN ('varnitsa', 'solyanaya_varnitsa')"
            " RETURNING *", (row["id"], vk_id))
        row = await cur.fetchone()
        if row is None:
            return None
        returned: dict[str, int] = {}
        if row["x"] is not None and row["y"] is not None:
            gcur = await db.execute(
                "SELECT * FROM garrisons WHERE x = ? AND y = ?", (row["x"], row["y"]))
            for g in await gcur.fetchall():
                army = json.loads(g["army_json"]) or {}
                for slot, count in army.items():
                    if not count:
                        continue
                    await db.execute(
                        "INSERT INTO armies (vk_id, slot, count) VALUES (?, ?, ?)"
                        " ON CONFLICT(vk_id, slot) DO UPDATE SET count = count + excluded.count",
                        (g["owner_vk_id"], slot, int(count)),
                    )
                    returned[slot] = returned.get(slot, 0) + int(count)
                await db.execute("DELETE FROM garrisons WHERE id = ?", (g["id"],))
        await db.commit()
        lost = dict(row)
        lost["returned_army"] = returned
        return lost


async def get_estate_at(x: int, y: int):
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM estates WHERE x = ? AND y = ? AND (expires_at IS NULL OR expires_at > ?)", (x, y, int(time.time())))
        row = await cur.fetchone()
        return dict(row) if row else None


async def create_wild_estate(x: int, y: int, estate_type: str, tier: int, expires_at: int) -> int | None:
    """Дикое владение на клетке — одно, и не больше трёх на локацию.

    Проверки идут под замком (`BEGIN IMMEDIATE`): «сначала SELECT, потом INSERT»
    двух проходов задачника успевало прочитать пусто обоим, и на одной клетке
    вставало два владения (тот же класс, что у кургана).
    """
    async with _session(isolation_level=None) as db:
        await db.execute("BEGIN IMMEDIATE")
        try:
            cur = await db.execute("SELECT id FROM estates WHERE x = ? AND y = ? AND (expires_at IS NULL OR expires_at > ?)", (x, y, int(time.time())))
            if await cur.fetchone():
                await db.execute("ROLLBACK")
                return None
            # Локация — фиксированный квадрат 10×10. Лимит применяется
            # ко всем записям, включая захваченные владения.
            lx, ly = (x // 10) * 10, (y // 10) * 10
            cur = await db.execute(
                "SELECT COUNT(*) FROM estates WHERE x >= ? AND x < ? AND y >= ? AND y < ?",
                (lx, lx + 10, ly, ly + 10),
            )
            if (await cur.fetchone())[0] >= 3:
                await db.execute("ROLLBACK")
                return None
            cur = await db.execute("INSERT INTO estates (vk_id, type, tier, x, y, expires_at) VALUES (?, ?, ?, ?, ?, ?)", (0, estate_type, tier, x, y, expires_at))
            eid = cur.lastrowid
            await db.execute("COMMIT")
        except Exception:
            await db.execute("ROLLBACK")
            raise
    return eid


async def count_wild_estates(now: int) -> int:
    """Сколько сейчас диких (ничейных) владений на карте."""
    async with _session() as db:
        cur = await db.execute(
            "SELECT COUNT(*) FROM estates WHERE vk_id = 0 AND (expires_at IS NULL OR expires_at > ?)",
            (now,),
        )
        return (await cur.fetchone())[0]


async def count_wild_silver_estates(now: int) -> int:
    """Сколько на карте диких (ничейных) серебряных владений (варниц)."""
    async with _session() as db:
        cur = await db.execute(
            "SELECT COUNT(*) FROM estates WHERE vk_id = 0 AND (expires_at IS NULL OR expires_at > ?) "
            "AND type IN ('varnitsa', 'solyanaya_varnitsa')",
            (now,),
        )
        return (await cur.fetchone())[0]


async def count_silver_estates(now: int) -> int:
    """Сколько серебряных владений в мире — и диких, и уже занятых.

    Лимит варниц — на весь мир, а не на ничейные: раньше считались только
    дикие, и после каждого разбора пяти рождались следующие пять — серебра
    в мире становилось всё больше, а драться за промыслы было незачем.
    """
    async with _session() as db:
        cur = await db.execute(
            "SELECT COUNT(*) FROM estates WHERE (expires_at IS NULL OR expires_at > ?) "
            "AND type IN ('varnitsa', 'solyanaya_varnitsa')",
            (now,),
        )
        return (await cur.fetchone())[0]


async def extend_estate(estate_id: int, sec: int) -> None:
    """Продляет срок владения — от текущего срока, а не от сегодняшнего дня."""
    now = int(time.time())
    async with _session() as db:
        await db.execute(
            "UPDATE estates SET expires_at = max(coalesce(expires_at, ?), ?) + ? WHERE id = ?",
            (now, now, sec, estate_id),
        )
        await db.commit()


async def speed_up_construction(vk_id: int, code: str) -> bool:
    """Срок стройки — на сейчас. Возвращает False, если стройки нет."""
    async with _session() as db:
        cur = await db.execute(
            "UPDATE buildings SET ready_at = ?"
            " WHERE vk_id = ? AND code = ? AND ready_at IS NOT NULL",
            (int(time.time()), vk_id, code),
        )
        await db.commit()
        return cur.rowcount > 0


async def claim_estate(estate_id: int, vk_id: int) -> bool:
    """Отдаёт дикое владение игроку.

    Соляной промысел у владельца не истекает. Обычная дача получает не меньше
    недели. Иначе захват владения, которому осталось два часа, был бы подарком
    на два часа: клетка пустела, а на ней вставало другое владение.
    """
    now = int(time.time())
    from game.estates import HOLD_EXTEND_SEC

    async with _session() as db:
        cur = await db.execute(
            "UPDATE estates SET vk_id = ?, expires_at = CASE"
            " WHEN type IN ('varnitsa', 'solyanaya_varnitsa') THEN NULL"
            " WHEN expires_at IS NULL THEN NULL"
            " ELSE max(expires_at, ?) END"
            " WHERE id = ? AND vk_id = 0 AND (expires_at IS NULL OR expires_at > ?)",
            (vk_id, now + HOLD_EXTEND_SEC, estate_id, now),
        )
        await db.commit()
        return cur.rowcount > 0


async def transfer_estate(estate_id: int, old_vk_id: int, new_vk_id: int) -> bool:
    """Передаёт владение новому хозяину.

    Соляной промысел становится бессрочным, обычная дача получает не меньше
    недели — новый хозяин не должен терять её через час после боя.
    """
    now = int(time.time())
    from game.estates import HOLD_EXTEND_SEC

    async with _session() as db:
        cur = await db.execute(
            "UPDATE estates SET vk_id = ?, expires_at = CASE"
            " WHEN type IN ('varnitsa', 'solyanaya_varnitsa') THEN NULL"
            " WHEN expires_at IS NULL THEN NULL"
            " ELSE max(expires_at, ?) END"
            " WHERE id = ? AND vk_id = ? AND (expires_at IS NULL OR expires_at > ?)",
            (new_vk_id, now + HOLD_EXTEND_SEC, estate_id, old_vk_id, now),
        )
        await db.commit()
        return cur.rowcount > 0


async def get_estates_in_area(x0: int, y0: int, x1: int, y1: int) -> list:
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT * FROM estates WHERE x BETWEEN ? AND ? AND y BETWEEN ? AND ? "
            "AND (expires_at IS NULL OR expires_at > ?) ORDER BY id ASC",
            (x0, x1, y0, y1, int(time.time())),
        )
        return [dict(r) for r in await cur.fetchall()]


async def cleanup_estates_in_area(x0: int, y0: int, x1: int, y1: int) -> int:
    """Убирает переполнение локаций 10×10 в показанном кадре.

    Владения игроков не трогаются: снимаются только дикие сверх трёх, иначе
    захваченная варница могла пропасть при простом открытии карты.
    """
    now = int(time.time())
    refunds: dict[int, dict[str, int]] = {}
    async with _session() as conn:
        conn.row_factory = aiosqlite.Row
        cur = await conn.execute(
            "SELECT id, vk_id, x, y FROM estates"
            " WHERE x BETWEEN ? AND ? AND y BETWEEN ? AND ? "
            "AND (expires_at IS NULL OR expires_at > ?) ORDER BY id ASC",
            (x0, x1, y0, y1, now),
        )
        rows = await cur.fetchall()
        from game.estates import overflow_estate_ids
        remove_ids = overflow_estate_ids(rows)
        remove = [(estate_id,) for estate_id in remove_ids]
        if remove:
            coords = [(row['x'], row['y']) for row in rows if row['id'] in remove_ids]
            await conn.executemany("DELETE FROM estates WHERE id = ?", remove)
            if coords:
                # Гарнизоны с удаляемых клеток возвращаются владельцам, а не
                # пропадают вместе с владением.
                gcur = await conn.execute(
                    "SELECT owner_vk_id, army_json FROM garrisons WHERE "
                    + " OR ".join("(x = ? AND y = ?)" for _ in coords),
                    [c for xy in coords for c in xy],
                )
                for g in await gcur.fetchall():
                    bucket = refunds.setdefault(int(g["owner_vk_id"]), {})
                    for slot, cnt in (json.loads(g["army_json"]) or {}).items():
                        if cnt:
                            bucket[slot] = bucket.get(slot, 0) + int(cnt)
                await conn.executemany("DELETE FROM garrisons WHERE x = ? AND y = ?", coords)
                await conn.commit()
                for vk_id, army in refunds.items():
                    for slot, cnt in army.items():
                        await conn.execute(
                            "INSERT INTO armies (vk_id, slot, count) VALUES (?, ?, ?) "
                            "ON CONFLICT(vk_id, slot) DO UPDATE SET count = count + excluded.count",
                            (vk_id, slot, cnt),
                        )
                    await conn.commit()
            await conn.commit()
    # Уведомления — после закрытия соединения с чисткой, чтобы не держать блокировку
    # и не открывать второе соединение под ней.
    for vk_id, army in refunds.items():
        await add_notification(
            vk_id,
            "🏞 Владение было утрачено. Гарнизон вернулся домой: "
            + ", ".join("{} ×{}".format(s, n) for s, n in army.items()),
        )
    return len(remove)


async def get_players_ids(min_created_hours: float = 0) -> list:
    async with _session() as db:
        if min_created_hours > 0:
            cur = await db.execute(
                "SELECT vk_id FROM players"
                " WHERE created_at <= datetime('now', ?)",
                (f"-{min_created_hours} hours",),
            )
        else:
            cur = await db.execute("SELECT vk_id FROM players")
        return [r[0] for r in await cur.fetchall()]


async def get_all_players() -> list:
    """Возвращает список всех игроков (dict)."""
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM players")
        return [dict(r) for r in await cur.fetchall()]


async def find_player_by_name(query: str, exclude_vk: int | None = None) -> dict | None:
    """Игрок по названию городища или имени — для команды «игрок <имя>».

    Сначала точное совпадение названия города (без учёта регистра), потом —
    по началу названия, затем по имени игрока. Возвращает dict или None.
    """
    q = (query or "").strip().lower()
    if not q:
        return None
    players = await get_all_players()
    if exclude_vk is not None:
        players = [p for p in players if int(p["vk_id"]) != int(exclude_vk)]

    def _city(p):
        return (p.get("city_name") or "").strip().lower()

    for p in players:
        if _city(p) == q:
            return p
    for p in players:
        if _city(p).startswith(q):
            return p
    for p in players:
        if (p.get("name") or "").strip().lower() == q:
            return p
    return None


async def execute_update(sql: str, params: tuple = ()) -> None:
    """Выполняет UPDATE/DELETE запрос."""
    async with _session() as db:
        await db.execute(sql, params)
        await db.commit()


async def get_players_with_pending(now: int) -> list:
    """vk_id игроков, у которых есть что завершиться в фоне.

    Только такие нуждаются в фоновом тике: созрела стройка/найм/исследование,
    вернулась экспедиция/разведка/патруль/шпион/поход/караван или не пройдена
    цепочка поручений. Игроки без активных таймеров и с пройденными
    поручениями тикаются лениво — при следующем сообщении.
    """
    rows = None
    async with _session() as db:
        try:
            cur = await db.execute(
                "SELECT DISTINCT vk_id FROM ("
                "  SELECT vk_id FROM buildings WHERE ready_at IS NOT NULL AND ready_at <= ?"
                "  UNION SELECT vk_id FROM trainings WHERE ready_at <= ?"
                "  UNION SELECT vk_id FROM researches WHERE ready_at <= ?"
                "  UNION SELECT vk_id FROM expeditions WHERE ready_at <= ?"
                "  UNION SELECT vk_id FROM scouts WHERE ready_at <= ?"
                "  UNION SELECT vk_id FROM patrols WHERE ready_at <= ?"
                "  UNION SELECT vk_id FROM spies WHERE ready_at <= ?"
                "  UNION SELECT vk_id FROM marches WHERE ready_at <= ?"
                "  UNION SELECT vk_from AS vk_id FROM transfers WHERE ready_at <= ?"
                "  UNION SELECT vk_id FROM players WHERE quest_step < 10"
                ")",
                # quest_step < 10 — порог «поручения ещё не все пройдены»
                # (совпадает с len(QUESTS) в game/quests.py).
                (now, now, now, now, now, now, now, now),
            )
            rows = [r[0] for r in await cur.fetchall()]
        except Exception:
            rows = None
    if rows is None:
        # Очень старая база без каких-то таблиц — откат на полный обход
        # (уже после закрытия соединения, чтобы не держать блокировку).
        return await get_players_ids()
    return rows


async def get_pending_raids(vk_id: int) -> list:
    """Ожидающие набеги ватаг на город игрока, ближайшие первыми."""
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT id, power, arrive_at, x, y FROM raids WHERE vk_id = ? ORDER BY arrive_at",
            (vk_id,),
        )
        return [dict(r) for r in await cur.fetchall()]


async def schedule_raid(vk_id: int, power: int, arrive_at: int,
                        x: int = 0, y: int = 0) -> None:
    async with _session() as db:
        await db.execute(
            "INSERT INTO raids (vk_id, power, arrive_at, x, y) VALUES (?, ?, ?, ?, ?)",
            (vk_id, power, arrive_at, x, y),
        )
        await db.commit()


async def get_camp_at(x: int, y: int):
    """Лагерь ватаги в точке или None."""
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM camps WHERE x = ? AND y = ?", (x, y))
        row = await cur.fetchone()
        return dict(row) if row else None


async def get_camps() -> list:
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM camps")
        return [dict(r) for r in await cur.fetchall()]


async def get_camps_in_area(x0: int, y0: int, x1: int, y1: int) -> list:
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT * FROM camps WHERE x BETWEEN ? AND ? AND y BETWEEN ? AND ?",
            (x0, x1, y0, y1),
        )
        return [dict(r) for r in await cur.fetchall()]


async def camps_count() -> int:
    async with _session() as db:
        cur = await db.execute("SELECT COUNT(*) FROM camps")
        return (await cur.fetchone())[0]


async def spawn_camp(x: int, y: int, power: int) -> int:
    async with _session() as db:
        cur = await db.execute(
            "INSERT INTO camps (x, y, power, created_at) VALUES (?, ?, ?, ?)",
            (x, y, power, int(time.time())),
        )
        await db.commit()
        return cur.lastrowid


async def remove_camp(camp_id: int) -> None:
    async with _session() as db:
        await db.execute("DELETE FROM camps WHERE id = ?", (camp_id,))
        await db.commit()


def _site_row(row) -> dict:
    data = dict(row)
    try:
        data["loot"] = json.loads(data.pop("loot_json", "{}") or "{}")
    except (TypeError, ValueError):
        data["loot"] = {}
    return data


async def get_site(site_id: int):
    """Событие на карте по номеру; просроченное не отдаём."""
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT * FROM sites WHERE id = ? AND expires_at > ?",
            (site_id, int(time.time())),
        )
        row = await cur.fetchone()
        return _site_row(row) if row else None


async def get_site_at(x: int, y: int):
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT * FROM sites WHERE x = ? AND y = ? AND expires_at > ?",
            (x, y, int(time.time())),
        )
        row = await cur.fetchone()
        return _site_row(row) if row else None


async def get_sites_in_area(x0: int, y0: int, x1: int, y1: int,
                            now: int | None = None) -> list:
    now = int(time.time()) if now is None else int(now)
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT * FROM sites WHERE x BETWEEN ? AND ? AND y BETWEEN ? AND ?"
            " AND expires_at > ?",
            (x0, x1, y0, y1, now),
        )
        return [_site_row(r) for r in await cur.fetchall()]


async def count_sites(now: int) -> int:
    async with _session() as db:
        cur = await db.execute(
            "SELECT COUNT(*) FROM sites WHERE expires_at > ?", (int(now),))
        return (await cur.fetchone())[0]


async def spawn_site(kind: str, x: int, y: int, guards: int, loot: dict,
                     science: int, gold: int, expires_at: int) -> int | None:
    async with _session() as db:
        try:
            cur = await db.execute(
                "INSERT INTO sites (kind, x, y, guards, loot_json, science, gold,"
                " expires_at, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (kind, x, y, int(guards), json.dumps(loot or {}), int(science),
                 int(gold), int(expires_at), int(time.time())),
            )
            await db.commit()
            return cur.lastrowid
        except aiosqlite.IntegrityError:
            await db.rollback()
            return None


async def take_site(site_id: int, now: int):
    """Забрать событие одной записью: второй конкурент получает None."""
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "DELETE FROM sites WHERE id = ? AND expires_at > ? RETURNING *",
            (site_id, int(now)),
        )
        row = await cur.fetchone()
        await db.commit()
        return _site_row(row) if row else None


async def remove_site(site_id: int) -> None:
    async with _session() as db:
        await db.execute("DELETE FROM sites WHERE id = ?", (site_id,))
        await db.commit()


async def expire_sites(now: int) -> int:
    async with _session() as db:
        cur = await db.execute("DELETE FROM sites WHERE expires_at <= ?", (int(now),))
        await db.commit()
        return cur.rowcount


async def pop_due_raids(now: int) -> list:
    """Забирает созревшие набеги. Возвращает [(id, vk_id, power)].
    Атомарно: DELETE…RETURNING — каждая строка достаётся ровно одному вызову,
    второй конкурентный вызов получает пустоту."""
    out = []
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "DELETE FROM raids WHERE arrive_at <= ? RETURNING id, vk_id, power", (now,)
        )
        rows = await cur.fetchall()
        out = [(r["id"], r["vk_id"], r["power"]) for r in rows]
        await db.commit()
    return out


def _raid_slot_losses(army: dict, total_lost: int) -> dict:
    """Распределяет total_lost потерь по родам войск пропорционально составу.

    Слабый род с парой бойцов может потерять ноль — бой не выкашивает
    «по одному с каждого рода»: потери ложатся на самые многочисленные ряды.
    """
    if total_lost <= 0:
        return {}
    present = {s: c for s, c in army.items() if c > 0}
    total = sum(present.values())
    if total <= 0:
        return {}
    total_lost = min(total_lost, total)
    exact = {s: c * total_lost / total for s, c in present.items()}
    base = {s: int(v) for s, v in exact.items()}
    remain = total_lost - sum(base.values())
    order = sorted(exact, key=lambda s: (exact[s] - int(exact[s]), random.random()), reverse=True)
    for s in order:
        if remain <= 0:
            break
        if base[s] < present[s]:
            base[s] += 1
            remain -= 1
    return {s: n for s, n in base.items() if n > 0}


async def apply_raid_result(vk_id: int, report: dict) -> dict:
    """Применяет исход набега: грабёж казны и потери войска.

    В report дополнительно кладутся фактические потери и лечение
    (report['losses'], report['saved']) и разграбленное (report['loot']),
    чтобы отчёт игроку совпадал со списанным из базы.
    """
    player = await get_player(vk_id)
    share = report["loot_share"]
    troop_share = report["troop_share"]
    res = {}
    loot = {}
    if not report["won"]:
        for k in ("gold", "wood", "grain", "stone", "iron"):
            res[k] = int(player[k] * (1 - share))
            if res[k] < player[k]:
                loot[k] = player[k] - res[k]
    else:
        res = {k: player[k] for k in ("gold", "wood", "grain", "stone", "iron")}
    report["loot"] = loot
    keys = list(res.keys())
    sets = ", ".join(f"{k} = ?" for k in keys)
    async with _session() as db:
        # Серебра в набеге нет (трофей убран с 18.09), поэтому казна трогает
        # только обычные ресурсы, а счётчик добытого серебра — не трогает.
        await db.execute(
            f"UPDATE players SET {sets} WHERE vk_id = ?",
            [*res.values(), vk_id],
        )
        await db.commit()
    army = await get_army(vk_id)
    total = sum(army.values())
    losses = {}
    if troop_share > 0 and total > 0:
        # Округление потерь: у целой армии урон ложится честной долей,
        # а не «процентом с каждого рода по отдельности».
        lost_total = int(round(total * troop_share))
        if random.random() < (total * troop_share - int(total * troop_share)):
            lost_total += 1
        if not report["won"]:
            lost_total = max(1, lost_total)  # разгром не бывает бескровным
        losses = _raid_slot_losses(army, lost_total)
    saved = {}
    if losses:
        # Лекари в городе вытаскивают раненых из сечи — как в обычном бою.
        from game.battle import apply_wounds
        losses, saved = apply_wounds(losses, army)
    # Списание — общим помощником исхода боя (game/outcome): он же возвращает
    # опись, поэтому в отчёте стоит то, что действительно списано с рати.
    from game.outcome import apply_battle_outcome
    ledger = await apply_battle_outcome(losses, city=vk_id)
    report["losses"] = ledger.get("vk:{}".format(vk_id), {})
    report["saved"] = saved
    estates_hit = await remove_random_estate(vk_id) if not report["won"] and random.random() < 0.25 else None
    fresh = await get_player(vk_id)
    fresh = dict(fresh)
    fresh["lost_estate"] = estates_hit
    return fresh


async def set_coords(vk_id: int, x: int, y: int) -> None:
    """Низкоуровневая запись координат для миграций и тестовых фикстур.

    Игровые действия должны пользоваться ``claim_city_coords``: он проверяет
    клетку и сохраняет координаты в одной транзакции.
    """
    async with _session() as db:
        await db.execute(
            "UPDATE players SET map_x = ?, map_y = ? WHERE vk_id = ?", (x, y, vk_id)
        )
        await db.commit()


async def get_all_city_coords() -> dict:
    """{vk_id: (x, y)} для занятых клеток."""
    async with _session() as db:
        cur = await db.execute(
            "SELECT vk_id, map_x, map_y FROM players WHERE map_x IS NOT NULL AND map_y IS NOT NULL"
        )
        return {row[0]: (row[1], row[2]) for row in await cur.fetchall()}


async def get_occupied_world_cells() -> set:
    """Клетки, занятые объектами мира: города, владения и лагеря ватаг.

    Нужно при выборе места для нового города (спавн, «дальше», рестарт),
    чтобы город не оказался поверх владения или лагеря.
    """
    cells = {tuple(v) for v in (await get_all_city_coords()).values()}
    for c in await get_camps():
        cells.add((c["x"], c["y"]))
    async with _session() as db:
        now = int(time.time())
        cur = await db.execute(
            "SELECT x, y FROM estates WHERE x IS NOT NULL AND y IS NOT NULL"
            " AND (expires_at IS NULL OR expires_at > ?)", (now,))
        for row in await cur.fetchall():
            cells.add((int(row[0]), int(row[1])))
    return cells


async def get_cities_in_area(x0: int, y0: int, x1: int, y1: int) -> list:
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT vk_id, city_name, nation, name, map_x, map_y FROM players"
            " WHERE map_x BETWEEN ? AND ? AND map_y BETWEEN ? AND ?",
            (x0, x1, y0, y1),
        )
        return [dict(r) for r in await cur.fetchall()]


async def get_city_at(x: int, y: int):
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT * FROM players WHERE map_x = ? AND map_y = ?", (x, y)
        )
        return await cur.fetchone()


async def get_scout(vk_id: int):
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM scouts WHERE vk_id = ?", (vk_id,))
        row = await cur.fetchone()
        return dict(row) if row else None


async def start_scout(vk_id: int, x: int, y: int, ready_at: int) -> None:
    async with _session() as db:
        await db.execute(
            "INSERT INTO scouts (vk_id, x, y, ready_at) VALUES (?, ?, ?, ?)"
            " ON CONFLICT(vk_id) DO UPDATE SET x = ?, y = ?, ready_at = ?",
            (vk_id, x, y, ready_at, x, y, ready_at),
        )
        await db.commit()


async def finish_scouts_due(now: int) -> list:
    """Возвращает [(vk_id, x, y)] созревших разведок.

    Забирает разведки АТОМАРНО одним DELETE…RETURNING и считает их в
    players.scouts_done — как экспедиции, чтобы поручение «первая разведка»
    могло опираться на счётчик, а не на побочные эффекты.
    """
    out = []
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "DELETE FROM scouts WHERE ready_at <= ?"
            " RETURNING vk_id, x, y",
            (now,),
        )
        rows = await cur.fetchall()
        for r in rows:
            await db.execute(
                "UPDATE players SET scouts_done = scouts_done + 1 WHERE vk_id = ?",
                (r["vk_id"],),
            )
            out.append((r["vk_id"], r["x"], r["y"]))
        await db.commit()
    return out


async def start_march(vk_id: int, x: int, y: int, army: dict, ready_at: int,
                      kind: str = "attack", target_kind: str = "",
                      target_id: int = 0) -> dict:
    async with _session() as db:
        cur = await db.execute(
            "INSERT INTO marches (vk_id, x, y, army_json, ready_at, kind, created_at, target_kind, target_id)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (vk_id, x, y, json.dumps(army), ready_at, kind, int(time.time()),
             target_kind, target_id),
        )
        await db.commit()
        return {"id": cur.lastrowid, "vk_id": vk_id, "x": x, "y": y,
                "army": dict(army), "ready_at": ready_at, "kind": kind,
                "target_kind": target_kind, "target_id": target_id}


async def schedule_return(vk_id: int, x: int, y: int, army: dict, ready_at: int,
                          loot: dict | None = None, kind: str = "return") -> None:
    """Обратный марш: войско возвращается из (x,y) домой через время пути.

    Добыча (loot) едет вместе с обозом и начисляется только по прибытии —
    в `_process_march` для kind='return'. Раньше трофеи падали на склад
    мгновенно, ещё когда рать шла домой.

    kind отличает обоз каравана («caravan_return», game/caravan) от рати из
    похода — весть о возвращении у них разная.
    """
    async with _session() as db:
        await db.execute(
            "INSERT INTO marches (vk_id, x, y, army_json, ready_at, kind, loot_json)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            (vk_id, x, y, json.dumps({s: c for s, c in army.items() if c}), ready_at,
             kind, json.dumps({r: v for r, v in (loot or {}).items() if v})),
        )
        await db.commit()


async def take_army(vk_id: int, wanted: dict) -> bool:
    """Забрать войско из города ОДНОЙ транзакцией — или не забирать вовсе.

    Зачем. Между чтением войска и его списанием проходит десяток `await`, а
    сообщения ВК приходят каждое своей задачей (`asyncio.create_task` в
    `vkbottle.framework.base`): два нажатия «всей армией» подряд выводили одну
    рать дважды, а из города она уходила один раз — `count` гасился в ноль.
    Здесь списание идёт под заявкой `count >= ?`, поэтому вторая команда
    получает отказ, а не второй отряд.

    False — войско не тронуто целиком (ни один род не списан).
    """
    from game.units import UNIT_BY_CODE
    clean = {s: int(c) for s, c in (wanted or {}).items()
             if s in UNIT_BY_CODE and int(c) > 0}
    if not clean:
        return False
    async with _session(isolation_level=None) as db:
        await db.execute("BEGIN IMMEDIATE")
        try:
            for slot, count in clean.items():
                cur = await db.execute(
                    "UPDATE armies SET count = count - ?"
                    " WHERE vk_id = ? AND slot = ? AND count >= ?",
                    (count, vk_id, slot, count),
                )
                if cur.rowcount == 0:
                    await db.execute("ROLLBACK")
                    return False
            await db.execute("COMMIT")
        except Exception:
            await db.execute("ROLLBACK")
            raise
    return True


async def get_march(vk_id: int):
    """Первый активный поход игрока (для совместимости)."""
    marches = await get_marches(vk_id)
    return marches[0] if marches else None


async def get_marches(vk_id: int) -> list:
    """Все активные походы игрока."""
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM marches WHERE vk_id = ? ORDER BY id", (vk_id,))
        out = []
        for r in await cur.fetchall():
            d = dict(r)
            d["army"] = json.loads(d.pop("army_json"))
            d["loot"] = json.loads(d.pop("loot_json", "{}") or "{}")
            out.append(d)
        return out


async def get_all_marches() -> list:
    """Все активные походы всех игроков сразу (army уже распакован).

    ready_at нужен тем, кто ждёт рать в пути: например, экран «Армия»
    показывает идущую подмогу со сроком прихода.
    """
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT vk_id, x, y, army_json, kind, ready_at FROM marches")
        return [
            {
                "vk_id": int(r["vk_id"]),
                "x": r["x"],
                "y": r["y"],
                "kind": r["kind"],
                "army": json.loads(r["army_json"]),
                "ready_at": int(r["ready_at"] or 0),
            }
            for r in await cur.fetchall()
        ]


async def get_army_in_marches(vk_id: int) -> dict:
    """Суммарное войско по всем активным походам игрока."""
    total = {}
    for march in await get_marches(vk_id):
        for slot, count in march["army"].items():
            total[slot] = total.get(slot, 0) + count
    return total


async def get_army_busy(vk_id: int) -> dict:
    """Войско вне города: походы, экспедиции, гарнизоны, караваны и сборы.

    Нужно для экрана «Армия», жалования вне города и диагностики — чтобы
    игрок видел всех своих воинов, а не только тех, кто дома. Не участвует
    в подсчёте свободного войска для новых походов (оно считается по armies
    города).
    """
    total = await get_army_in_marches(vk_id)
    for exp in await get_expeditions(vk_id):
        army = exp.get("army") or exp.get("army_json")
        if isinstance(army, str):
            import json as _json
            army = _json.loads(army)
        for slot, count in (army or {}).items():
            total[slot] = total.get(slot, 0) + count
    # Гарнизоны владений — войско стоит вне города и не видно на экране
    # «Армия»: игроки считали его «пропавшим».
    for g in await get_own_garrisons(vk_id):
        for slot, count in (g.get("army") or {}).items():
            total[slot] = total.get(slot, 0) + count
    # Караваны (покупка с рынка, дань) — обоз и охрана в пути.
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT army_json FROM transfers WHERE vk_from = ?", (vk_id,))
        for r in await cur.fetchall():
            army = json.loads(r["army_json"] or "{}")
            for slot, count in (army or {}).items():
                total[slot] = total.get(slot, 0) + count
    # Сборы братчины: рать дошла до точки и живёт вкладом в записи сбора —
    # без этого счёта она пропадала и из глаза, и из жалования (см.
    # get_army_in_gathers).
    for slot, count in (await get_army_in_gathers(vk_id)).items():
        total[slot] = total.get(slot, 0) + count
    return total


async def finish_marches_due(now: int) -> list:
    """Возвращает [{vk_id, x, y, army, kind}] созревших походов.

    Атомарно: DELETE…RETURNING — каждый поход достаётся ровно одному
    вызову. Раньше SELECT-затем-DELETE при двух работающих экземплярах
    бота разрешал один и тот же поход дважды (удвоение войска).
    """
    out = []
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "DELETE FROM marches WHERE ready_at <= ? AND held_until <= ?"
            " RETURNING id, vk_id, x, y, army_json, kind, created_at, target_kind, target_id, loot_json",
            (now, now),
        )
        for r in await cur.fetchall():
            loot_raw = r["loot_json"] if "loot_json" in r.keys() else "{}"
            out.append({
                "id": r["id"],
                "vk_id": r["vk_id"],
                "x": r["x"],
                "y": r["y"],
                "army": json.loads(r["army_json"]),
                "kind": r["kind"] if "kind" in r.keys() else "attack",
                "created_at": r["created_at"] if "created_at" in r.keys() else 0,
                "target_kind": r["target_kind"] if "target_kind" in r.keys() else "",
                "target_id": r["target_id"] if "target_id" in r.keys() else 0,
                "loot": json.loads(loot_raw or "{}"),
            })
        await db.commit()
    return out


async def apply_losses(vk_id: int, losses: dict) -> None:
    for slot, lost in losses.items():
        army = await get_army(vk_id)
        if army.get(slot):
            await add_army(vk_id, slot, -min(lost, army[slot]))


async def schedule_transfer(vk_from: int, x: int, y: int, res: dict, ready_at: int,
                            kind: str = "transfer", army: dict | None = None) -> int:
    """Обоз в путь: доставка по прибытии смотрит на kind (`sweepers`).

    kind различает, кому добро: «transfer» — город на клетке, «keep_gift» —
    казна братчины, что держит крепость (game/keep_war), «caravan» — караван
    игроку с обозом и охраной (game/caravan). army — тот самый отряд: он
    ушёл из города и едет с грузом, а в пути им обороняется обоз.
    """
    async with _session() as db:
        cur = await db.execute(
            "INSERT INTO transfers (vk_from, x, y, res_json, ready_at, created_at,"
            " kind, army_json) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (vk_from, x, y, json.dumps(res), ready_at, int(time.time()), kind,
             json.dumps({s: c for s, c in (army or {}).items() if c})),
        )
        await db.commit()
        return cur.lastrowid


async def set_transfer_army(tid: int, army: dict) -> None:
    """Записывает уцелевший отряд каравана: охрана поредела в бою."""
    async with _session() as db:
        await db.execute("UPDATE transfers SET army_json = ? WHERE id = ?",
                         (json.dumps({s: c for s, c in (army or {}).items() if c}),
                          int(tid)))
        await db.commit()


async def schedule_market_transport(vk_from: int, x: int, y: int, res: dict,
                                    army: dict, ready_at: int) -> int:
    """Доставка покупки с рынка: обозники с охраной везут товар обратно.

    army — обозники и охрана, которые физически ушли из города (возвращаются
    вместе с покупкой).
    """
    async with _session() as db:
        cur = await db.execute(
            "INSERT INTO transfers (vk_from, x, y, res_json, ready_at, created_at, kind, army_json)"
            " VALUES (?, ?, ?, ?, ?, ?, 'market', ?)",
            (vk_from, x, y, json.dumps(res), ready_at, int(time.time()),
             json.dumps({s: c for s, c in army.items() if c})),
        )
        await db.commit()
        return cur.lastrowid


async def count_recent_transfers(vk_from: int, window_sec: int = 24 * 3600) -> int:
    """Сколько караванов игрок отправил за последние сутки."""
    async with _session() as db:
        cur = await db.execute(
            "SELECT COUNT(*) FROM transfers WHERE vk_from = ? AND created_at >= ?",
            (vk_from, int(time.time()) - window_sec),
        )
        row = await cur.fetchone()
        return row[0] or 0


async def get_transfers(vk_from: int) -> list:
    """Активные караваны игрока: [{x, y, res, ready_at}]."""
    out = []
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT * FROM transfers WHERE vk_from = ? ORDER BY id", (vk_from,)
        )
        for r in await cur.fetchall():
            out.append({
                "x": r["x"], "y": r["y"],
                "res": json.loads(r["res_json"]), "ready_at": r["ready_at"],
            })
    return out


async def finish_transfers_due(now: int) -> list:
    """Возвращает [{vk_from, x, y, res, kind, army}] доставленных караванов.
    Атомарно: DELETE…RETURNING — каждый караван достаётся ровно одному вызову."""
    out = []
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "DELETE FROM transfers WHERE ready_at <= ? AND held_until <= ?"
            " RETURNING vk_from, x, y, res_json, kind, army_json", (now, now),
        )
        rows = await cur.fetchall()
        out = [{
            "vk_from": r["vk_from"],
            "x": r["x"],
            "y": r["y"],
            "res": json.loads(r["res_json"]),
            "kind": r["kind"] if "kind" in r.keys() else "transfer",
            "army": json.loads(r["army_json"] if "army_json" in r.keys() else "{}"),
        } for r in rows]
        await db.commit()
    return out


async def scouted_locations(vk_id: int) -> list:
    """Разведанные локации 10×10 игрока: [(lx, ly), …]."""
    out = []
    async with _session() as db:
        cur = await db.execute(
            "SELECT lx, ly FROM scouted_locations WHERE vk_id = ? ORDER BY discovered_at DESC",
            (vk_id,),
        )
        for r in await cur.fetchall():
            out.append((r[0], r[1]))
    return out


async def add_scouted_locations(vk_id: int, points: list, max_count: int = 120) -> None:
    """Записывает локации 10×10 как разведанные (карта для «Походов»).

    Старые записи сверх лимита срезаются — карта не растёт бесконечно.
    """
    import time as _t
    if not points:
        return
    now = int(_t.time())
    async with _session() as db:
        for lx, ly in points:
            await db.execute(
                "INSERT INTO scouted_locations (vk_id, lx, ly, discovered_at) VALUES (?, ?, ?, ?) "
                "ON CONFLICT(vk_id, lx, ly) DO UPDATE SET discovered_at = excluded.discovered_at",
                (vk_id, int(lx), int(ly), now),
            )
        cur = await db.execute(
            "SELECT COUNT(*) FROM scouted_locations WHERE vk_id = ?", (vk_id,))
        total = (await cur.fetchone())[0]
        if total > max_count:
            await db.execute(
                "DELETE FROM scouted_locations WHERE vk_id = ? AND discovered_at IN "
                "(SELECT discovered_at FROM scouted_locations WHERE vk_id = ? "
                " ORDER BY discovered_at ASC LIMIT ?)",
                (vk_id, vk_id, total - max_count),
            )
        await db.commit()


async def get_active_marches(now: int = 0) -> list:
    """Все марши игроков, ещё в пути: [{id, vk_id, x, y, army, ready_at,
    created_at, kind, target_kind, target_id, loot, alerted}]."""
    import time as _t
    if not now:
        now = int(_t.time())
    out = []
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT * FROM marches WHERE ready_at > ? ORDER BY ready_at", (now,))
        for r in await cur.fetchall():
            out.append({
                "id": r["id"],
                "vk_id": r["vk_id"],
                "x": r["x"],
                "y": r["y"],
                "army": json.loads(r["army_json"] or "{}"),
                "ready_at": r["ready_at"],
                "created_at": r["created_at"] if "created_at" in r.keys() else 0,
                "kind": r["kind"],
                "loot": json.loads(r["loot_json"] or "{}") if "loot_json" in r.keys() else {},
                # alerted: о рати уже предупредили обороняющийся город (встречный бой).
                "alerted": int(r["alerted"]) if "alerted" in r.keys() else 0,
                "target_kind": r["target_kind"] if "target_kind" in r.keys() else "",
                "target_id": r["target_id"] if "target_id" in r.keys() else 0,
            })
    return out


async def get_march_by_id(mid: int):
    """Активный марш по id или None (армия уже распарсена)."""
    import time as _t
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT * FROM marches WHERE id = ? AND ready_at > ?", (mid, int(_t.time())))
        r = await cur.fetchone()
        if not r:
            return None
        d = dict(r)
        d["army"] = json.loads(d.get("army_json") or "{}")
        return d


async def delete_march_by_id(mid: int) -> bool:
    """Снимает поход (вражеская рать разбита в поле).

    False — строки уже нет: поход разрешил кто-то другой, и остатки этой рати
    домой отправлять нельзя, иначе войско придёт вторым рейсом.
    """
    async with _session() as db:
        cur = await db.execute("DELETE FROM marches WHERE id = ?", (mid,))
        await db.commit()
        return cur.rowcount > 0


# Строки, которые едут по карте и потому могут быть заняты чужим боем.
# Имя таблицы берётся только отсюда — в SQL не попадает ничего извне.
_TRAVEL_ROWS = {"march": "marches", "transfer": "transfers"}


def _travel_table(kind: str) -> str:
    table = _TRAVEL_ROWS.get(kind)
    if not table:
        raise ValueError("неизвестная строка в пути: {!r}".format(kind))
    return table


async def hold_row(kind: str, row_id: int, until: int, now: int = 0) -> bool:
    """Заявка на чужую строку в пути (поход или караван): право на исход боя.

    Бой идёт десятки `await`, и за это время строка могла созреть — тогда её
    уже забрал задачник (`finish_marches_due`/`finish_transfers_due`: там
    `DELETE … RETURNING`), и рать или обоз уехали своим ходом. Заявка ставит
    столбик `held_until` и отодвигает срок строки: и задачник, и всякий другой
    дележник чужих строк видят, что она занята.

    Одним UPDATE, без SELECT и без окна между ними: право достаётся ровно
    одному вызову — свободна та строка, чей `held_until` уже прошёл. Ноль строк
    и False значит, что строку держит кто-то другой или её уже нет в базе.
    """
    now = int(now or time.time())
    table = _travel_table(kind)          # белый список — до соединения, не под ним
    async with _session() as db:
        cur = await db.execute(
            "UPDATE {} SET held_until = ?, ready_at = MAX(ready_at, ?)"
            " WHERE id = ? AND held_until <= ?".format(table),
            (int(until), int(until), int(row_id), now),
        )
        await db.commit()
        return cur.rowcount > 0


async def release_row(kind: str, row_id: int, until: int, ready_at: int) -> bool:
    """Отпускает заявку: строке возвращается прежний срок (бой не состоялся).

    Сверяется срок заявки: если исход уже записан
    (`delete_march_by_id`/`update_march_army`/`remove_transfer`), права с таким
    сроком на строке нет и отпускать нечего — False.
    """
    table = _travel_table(kind)          # белый список — до соединения, не под ним
    async with _session() as db:
        cur = await db.execute(
            "UPDATE {} SET held_until = 0, ready_at = ?"
            " WHERE id = ? AND held_until = ?".format(table),
            (int(ready_at), int(row_id), int(until)),
        )
        await db.commit()
        return cur.rowcount > 0


async def update_march_army(march_id: int, army: dict, ready_at: int) -> bool:
    """Кладёт уцелевшую рать в поход (после заявки `hold_row`).

    Заявка этим же действием снимается (`held_until` = 0): исход записан, и
    поход идёт дальше своим ходом. False — строки уже нет: поход разрешил
    кто-то другой, и остатки этой рати домой отправлять нельзя, иначе войско
    придёт вторым рейсом.
    """
    clean = {s: int(c) for s, c in (army or {}).items() if c}
    async with _session() as db:
        cur = await db.execute(
            "UPDATE marches SET army_json = ?, ready_at = ?, held_until = 0 WHERE id = ?",
            (json.dumps(clean), int(ready_at), int(march_id)),
        )
        await db.commit()
        return cur.rowcount > 0


async def get_active_transfers(now: int = 0) -> list:
    """Все караваны, ещё не доставленные: [{id, vk_from, x, y, res, ready_at,
    created_at, kind, army}] — для списка «караваны» и перехвата."""
    import time as _t
    if not now:
        now = int(_t.time())
    out = []
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT * FROM transfers WHERE ready_at > ? ORDER BY ready_at", (now,)
        )
        for r in await cur.fetchall():
            out.append({
                "id": r["id"],
                "vk_from": r["vk_from"],
                "x": r["x"],
                "y": r["y"],
                "res": json.loads(r["res_json"]),
                "ready_at": r["ready_at"],
                "created_at": r["created_at"] if "created_at" in r.keys() else 0,
                "kind": r["kind"] if "kind" in r.keys() else "transfer",
                "army": json.loads(r["army_json"] if "army_json" in r.keys() else "{}"),
            })
    return out


async def remove_transfer(tid: int) -> bool:
    """Удаляет караван (разграблен). Возвращает True, если он ещё был в пути."""
    async with _session() as db:
        cur = await db.execute("DELETE FROM transfers WHERE id = ? AND ready_at > ?",
                               (tid, int(time.time())))
        await db.commit()
        return cur.rowcount > 0


async def count_recent_intercepts(vk_id: int, window_sec: int = 24 * 3600) -> int:
    """Сколько перехватов игрок отправил за последние сутки."""
    async with _session() as db:
        cur = await db.execute(
            "SELECT COUNT(*) FROM marches WHERE vk_id = ? AND kind = 'intercept' "
            "AND created_at >= ?",
            (vk_id, int(time.time()) - window_sec),
        )
        row = await cur.fetchone()
        return row[0] or 0


async def create_clan(leader_vk_id: int, name: str) -> int:
    """Заводит братчину и записывает главу — одним замком (`BEGIN IMMEDIATE`).

    Проверки идут по тому же состоянию, которое потом меняется: раньше
    «свободен ли глава» и «свободно ли имя» читались отдельными запросами, а
    писались после, поэтому два одновременных «братчина создать» от одного
    игрока могли завести два клана, из которых один тут же оставался без
    единого участника. Осиротевшие членства (ссылки на удалённый клан)
    по-прежнему вычищаются — из-за них создание и падало.
    Повтор имени по-прежнему роняет `IntegrityError` (проверка уникальности — в схеме).
    """
    async with _session(isolation_level=None) as db:
        await db.execute("BEGIN IMMEDIATE")
        try:
            cur = await db.execute(
                "SELECT m.clan_id FROM clan_members m JOIN clans c ON c.id = m.clan_id"
                " WHERE m.vk_id = ?", (leader_vk_id,))
            if await cur.fetchone() is not None:
                await db.execute("ROLLBACK")
                return None
            # Строка на удалённый клан блокировала создание — снимаем её.
            await db.execute("DELETE FROM clan_members WHERE vk_id = ?", (leader_vk_id,))
            cur = await db.execute(
                "INSERT INTO clans (name, leader_vk_id) VALUES (?, ?)",
                (name, leader_vk_id),
            )
            clan_id = cur.lastrowid
            await db.execute(
                "INSERT INTO clan_members (vk_id, clan_id, role) VALUES (?, ?, 'leader')",
                (leader_vk_id, clan_id),
            )
            await db.execute("COMMIT")
        except Exception:
            await db.execute("ROLLBACK")
            raise
    return clan_id


async def rename_clan(clan_id: int, name: str) -> None:
    """Переименование братчины (глава)."""
    async with _session() as db:
        await db.execute("UPDATE clans SET name = ? WHERE id = ?", (name, clan_id))
        await db.commit()


async def get_clan(clan_id: int):
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM clans WHERE id = ?", (clan_id,))
        return await cur.fetchone()


async def get_member_clan(vk_id: int):
    """Клан игрока или None.

    Вместе с членством отдаём и чины братчины (`member_post` — свой, `post_*` —
    кто держит остальные): права считаются по этой же строке, без второго
    запроса на каждую проверку (см. game/clan_rights.py).
    """
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT c.*, m.role AS member_role, m.post AS member_post,"
            " (SELECT vk_id FROM clan_members WHERE clan_id = c.id AND post = 'voivode') AS post_voivode,"
            " (SELECT vk_id FROM clan_members WHERE clan_id = c.id AND post = 'treasurer') AS post_treasurer,"
            " (SELECT vk_id FROM clan_members WHERE clan_id = c.id AND post = 'scout') AS post_scout,"
            " (SELECT vk_id FROM clan_members WHERE clan_id = c.id AND post = 'envoy') AS post_envoy"
            " FROM clans c JOIN clan_members m ON m.clan_id = c.id"
            " WHERE m.vk_id = ?",
            (vk_id,),
        )
        return await cur.fetchone()


async def assign_clan_post(clan_id: int, vk_id: int, post: str) -> bool:
    """Отдать чин участнику: чина держит один человек — прежний его теряет.

    Снятие и выдача — в одной заявке (BEGIN IMMEDIATE), иначе два назначения
    разом оставляли бы двух воевод. `post` пустой — снять чин.
    """
    async with _session() as db:
        await db.execute("BEGIN IMMEDIATE")
        if post:
            await db.execute(
                "UPDATE clan_members SET post = '' WHERE clan_id = ? AND post = ?",
                (clan_id, post),
            )
        cur = await db.execute(
            "UPDATE clan_members SET post = ? WHERE vk_id = ? AND clan_id = ?",
            (post or "", vk_id, clan_id),
        )
        await db.commit()
        return cur.rowcount > 0


async def clan_posts(clan_id: int) -> dict:
    """Кто в братчине держит чины: {код чина: имя держащего}."""
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT m.post, p.name FROM clan_members m JOIN players p ON p.vk_id = m.vk_id"
            " WHERE m.clan_id = ? AND m.post != ''",
            (clan_id,),
        )
        return {r["post"]: r["name"] for r in await cur.fetchall()}


async def set_clan_role(vk_id: int, role: str) -> bool:
    async with _session() as db:
        cur = await db.execute(
            "UPDATE clan_members SET role = ? WHERE vk_id = ?", (role, vk_id)
        )
        await db.commit()
        return cur.rowcount > 0


async def get_clan_role(vk_id: int) -> str:
    async with _session() as db:
        cur = await db.execute("SELECT role FROM clan_members WHERE vk_id = ?", (vk_id,))
        row = await cur.fetchone()
        return row[0] if row else "member"


async def log_raid(vk_id: int, target_vk_id: int, x: int, y: int,
                   kind: str = "rob") -> None:
    """Запись о городском ударе для дневного лимита (марши после боя удаляются)."""
    async with _session() as db:
        await db.execute(
            "INSERT INTO raid_log (vk_id, target_vk_id, x, y, ts, kind)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            (vk_id, target_vk_id, x, y, int(time.time()), kind),
        )
        await db.execute("DELETE FROM raid_log WHERE ts < ?", (int(time.time()) - 3 * 86400,))
        await db.commit()


async def count_recent_raids(vk_id: int, x: int, y: int, within_sec: int,
                             kind: str | None = None) -> int:
    """Сколько ударов по городу за окно; kind сужает счёт до одного вида."""
    sql = "SELECT COUNT(*) FROM raid_log WHERE vk_id = ? AND x = ? AND y = ? AND ts >= ?"
    args: list = [vk_id, int(x), int(y), int(time.time()) - within_sec]
    if kind:
        sql += " AND kind = ?"
        args.append(kind)
    async with _session() as db:
        cur = await db.execute(sql, args)
        return (await cur.fetchone())[0]


# Дневной лимит набегов ватаг считается по raid_log (target_vk_id = 0). Здесь
# раньше стояла ещё одна такая же функция по battle_history — её молча закрывал
# этот второй def с тем же именем, поэтому мёртвая копия убрана.
async def count_recent_wataga_raids(vk_id: int, within_sec: int) -> int:
    """Набеги ватаг по игроку за окно (для дневного лимита): raid_log с target_vk_id = 0."""
    async with _session() as db:
        cur = await db.execute(
            "SELECT COUNT(*) FROM raid_log WHERE vk_id = ? AND target_vk_id = 0 AND ts >= ?",
            (vk_id, int(time.time()) - within_sec),
        )
        return (await cur.fetchone())[0]


async def add_population_debt(vk_id: int, delta: int) -> None:
    """Угнанные/потерянные жители: возвращаются постепенно (см. game/tick.py)."""
    async with _session() as db:
        await db.execute(
            "UPDATE players SET population_debt = MAX(0, population_debt + ?) WHERE vk_id = ?",
            (delta, vk_id),
        )
        await db.commit()


async def join_clan(vk_id: int, clan_id: int) -> bool:
    """Вступление в братчину заявкой. False — игрок уже в другой братчине.

    Членство одно на игрока (первичный ключ по `vk_id`), но раньше оно
    перезаписывалось вслепую (`INSERT OR REPLACE`): пришедшее в тот же момент
    второе приглашение уводило игрока из первой братчины вместе с его ролью,
    а глава мог оказаться участником чужого клана. Теперь повтор в ту же
    братчину — «уже здесь» (роль цела), в чужую — отказ.
    """
    async with _session(isolation_level=None) as db:
        await db.execute("BEGIN IMMEDIATE")
        try:
            cur = await db.execute(
                "SELECT 1 FROM clans WHERE id = ?", (clan_id,))
            if await cur.fetchone() is None:
                await db.execute("ROLLBACK")
                return False
            cur = await db.execute(
                "SELECT clan_id, role FROM clan_members WHERE vk_id = ?", (vk_id,))
            row = await cur.fetchone()
            if row is None:
                await db.execute(
                    "INSERT INTO clan_members (vk_id, clan_id, role) VALUES (?, ?, 'member')",
                    (vk_id, clan_id),
                )
                await db.execute("COMMIT")
                return True
            if int(row[0]) == int(clan_id):
                # Уже здесь: роль и участие не трогаем.
                await db.execute("ROLLBACK")
                return True
            await db.execute("ROLLBACK")
            return False
        except Exception:
            await db.execute("ROLLBACK")
            raise


async def leave_clan(vk_id: int) -> int | None:
    """Выход из клана. Возвращает clan_id или None.

    Строка берётся заявкой (`DELETE … RETURNING`): два одновременных выхода
    (своим ходом и исключением главы) вернут clan_id один раз, а не доложат
    о выходе дважды.
    """
    async with _session() as db:
        cur = await db.execute(
            "DELETE FROM clan_members WHERE vk_id = ? RETURNING clan_id", (vk_id,))
        row = await cur.fetchone()
        await db.commit()
        return row[0] if row else None


# --- Приглашения и заявки в братчину (clan_pending) ---
# kind: 'invite' — глава пригласил игрока; 'apply' — игрок подал заявку.


async def add_clan_pending(clan_id: int, vk_id: int, kind: str) -> bool:
    """Создать приглашение/заявку. False, если такая уже есть.

    Заявку держит уникальность `(clan_id, vk_id, kind)`: вставка идёт
    `INSERT OR IGNORE`, а ответ считается по числу вставленных строк — тот же
    результат, что и раньше, но без глотания настоящих ошибок БД.
    """
    async with _session() as db:
        cur = await db.execute(
            "INSERT OR IGNORE INTO clan_pending (clan_id, vk_id, kind, created_at)"
            " VALUES (?, ?, ?, ?)",
            (clan_id, vk_id, kind, int(time.time())),
        )
        await db.commit()
        return cur.rowcount > 0


async def get_clan_pending(clan_id: int, kind: str) -> list:
    """Ожидающие заявки/приглашения братчины (новые первыми)."""
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT * FROM clan_pending WHERE clan_id = ? AND kind = ? ORDER BY id",
            (clan_id, kind),
        )
        return [dict(r) for r in await cur.fetchall()]


async def get_pending_for_player(vk_id: int, kind: str) -> list:
    """Приглашения/заявки игрока (новые первыми)."""
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT * FROM clan_pending WHERE vk_id = ? AND kind = ? ORDER BY id DESC",
            (vk_id, kind),
        )
        return [dict(r) for r in await cur.fetchall()]


async def remove_clan_pending(pending_id: int) -> None:
    async with _session() as db:
        await db.execute("DELETE FROM clan_pending WHERE id = ?", (pending_id,))
        await db.commit()


async def cleanup_old_pending(now: int, max_age_sec: int = 3 * 86400) -> int:
    """Чистит протухшие приглашения/заявки старше max_age_sec."""
    async with _session() as db:
        cur = await db.execute(
            "DELETE FROM clan_pending WHERE created_at < ?", (now - max_age_sec,)
        )
        await db.commit()
        return cur.rowcount or 0


# --- События и караваны ---


async def get_event_candidates(now: int) -> list:
    """Игроки, которым пора выдать случайное событие."""
    async with _session() as db:
        cur = await db.execute("SELECT vk_id FROM event_log WHERE next_at <= ?", (now,))
        return [r[0] for r in await cur.fetchall()]


async def get_eventless_players() -> list:
    """Игроки без расписания событий — им надо выдать первое событие."""
    async with _session() as db:
        cur = await db.execute(
            "SELECT vk_id FROM players WHERE vk_id NOT IN (SELECT vk_id FROM event_log)"
        )
        return [r[0] for r in await cur.fetchall()]


async def reschedule_event(vk_id: int, next_at: int) -> None:
    async with _session() as db:
        await db.execute(
            "INSERT INTO event_log (vk_id, next_at) VALUES (?, ?)"
            " ON CONFLICT(vk_id) DO UPDATE SET next_at = excluded.next_at",
            (vk_id, next_at),
        )
        await db.commit()


async def spawn_caravan(vk_id: int, expires_at: int, loot: dict, guards: int) -> None:
    """Купеческий караван у ворот: ждёт решения, пока не уйдёт."""
    async with _session() as db:
        await db.execute(
            "INSERT OR REPLACE INTO caravan_raids (vk_id, expires_at, loot_json, guards)"
            " VALUES (?, ?, ?, ?)",
            (vk_id, expires_at, json.dumps(loot, ensure_ascii=False), guards),
        )
        await db.commit()


async def get_caravan(vk_id: int):
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM caravan_raids WHERE vk_id = ?", (vk_id,))
        return await cur.fetchone()


async def remove_caravan(vk_id: int) -> None:
    async with _session() as db:
        await db.execute("DELETE FROM caravan_raids WHERE vk_id = ?", (vk_id,))
        await db.commit()


async def cleanup_expired_caravans(now: int) -> int:
    """Караваны, не разграбленные в срок, уходят мимо."""
    async with _session() as db:
        cur = await db.execute("DELETE FROM caravan_raids WHERE expires_at < ?", (now,))
        await db.commit()
        return cur.rowcount or 0


async def reset_player(vk_id: int) -> None:
    """Полный сброс прогресса игрока (для «начать заново»):
    стирает реальный аккаунт и все его данные.
    Клан главы распускается, иначе — выход из братчины."""
    async with _session() as db:
        cur = await db.execute(
            "SELECT clan_id FROM clan_members WHERE vk_id = ?", (vk_id,))
        mem = await cur.fetchone()
        if mem:
            clan_id = mem[0]
            cur = await db.execute(
                "SELECT leader_vk_id FROM clans WHERE id = ?", (clan_id,))
            owner = await cur.fetchone()
            if owner and owner[0] == vk_id:
                await db.execute("DELETE FROM clans WHERE id = ?", (clan_id,))
                await db.execute(
                    "DELETE FROM clan_members WHERE clan_id = ?", (clan_id,))
                await db.execute(
                    "DELETE FROM clan_diplomacy WHERE clan_a = ? OR clan_b = ?",
                    (clan_id, clan_id))
                await db.execute(
                    "DELETE FROM rallies WHERE clan_id = ?", (clan_id,))
            else:
                await db.execute(
                    "DELETE FROM clan_members WHERE vk_id = ?", (vk_id,))
        for t in ("players", "buildings", "armies", "trainings", "sciences",
                  "researches", "expeditions", "artefacts", "estates", "scouts",
                  "marches", "buffs", "achievements", "notifications",
                  "patrols", "discoveries", "spies"):
            await db.execute("DELETE FROM {} WHERE vk_id = ?".format(t), (vk_id,))
        await db.execute("DELETE FROM transfers WHERE vk_from = ?", (vk_id,))
        await db.execute("DELETE FROM garrisons WHERE owner_vk_id = ?", (vk_id,))
        await db.execute("DELETE FROM market_orders WHERE seller_vk_id = ?", (vk_id,))
        await db.execute("DELETE FROM raids WHERE vk_id = ?", (vk_id,))
        await db.execute("DELETE FROM raid_log WHERE vk_id = ?", (vk_id,))
        await db.execute("DELETE FROM rallies WHERE initiator_vk_id = ?", (vk_id,))
        await db.commit()


async def clan_member_ids(clan_id: int) -> list:
    async with _session() as db:
        cur = await db.execute(
            "SELECT vk_id FROM clan_members WHERE clan_id = ?", (clan_id,)
        )
        return [r[0] for r in await cur.fetchall()]


async def clan_members_info(clan_id: int) -> list:
    """Участники братчины: [{vk_id, name, city_name, role}] (глава первым)."""
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT m.vk_id, m.role, m.post, p.name, p.city_name FROM clan_members m"
            " JOIN players p ON p.vk_id = m.vk_id WHERE m.clan_id = ?"
            " ORDER BY CASE m.role WHEN 'leader' THEN 0 WHEN 'officer' THEN 1 ELSE 2 END, m.vk_id",
            (clan_id,),
        )
        return [dict(r) for r in await cur.fetchall()]


async def clan_science_inputs(clan_id: int) -> list:
    """Всё, из чего складывается наука братчины, — по строке на участника.

    Прибавка у каждого своя (двор, капище, науки, знамёна), но данные берём
    четырьмя заявками на всю братчину, а не тремя на каждого её участника:
    экран Скрижали показывает, сколько она собирает в час, и стучаться за
    каждым по три раза было бы расточительно.

    Возвращает [{vk_id, levels, learned, banners}] — ровно в том виде, в каком
    это ждут `game.tick.science_per_hour` и `game.banners.banner_effects`.
    Считать их тут нельзя: числа о зданиях и науках живут в игре, и второй
    список «какие здания дают науку» разъехался бы с первым.
    """
    async with _session() as db:
        cur = await db.execute(
            "SELECT vk_id FROM clan_members WHERE clan_id = ?", (clan_id,))
        members = {int(row[0]): {"vk_id": int(row[0]), "levels": {},
                                 "learned": set(), "banners": set()}
                   for row in await cur.fetchall()}
        if not members:
            return []
        cur = await db.execute(
            "SELECT b.vk_id, b.code, b.level FROM buildings b"
            " JOIN clan_members m ON m.vk_id = b.vk_id WHERE m.clan_id = ?",
            (clan_id,))
        for vk_id, code, level in await cur.fetchall():
            if int(vk_id) in members:
                members[int(vk_id)]["levels"][code] = {"level": int(level or 0)}
        cur = await db.execute(
            "SELECT s.vk_id, s.code FROM sciences s"
            " JOIN clan_members m ON m.vk_id = s.vk_id WHERE m.clan_id = ?",
            (clan_id,))
        for vk_id, code in await cur.fetchall():
            if int(vk_id) in members:
                members[int(vk_id)]["learned"].add(code)
        cur = await db.execute(
            "SELECT b.vk_id, b.code FROM banners b"
            " JOIN clan_members m ON m.vk_id = b.vk_id WHERE m.clan_id = ?",
            (clan_id,))
        for vk_id, code in await cur.fetchall():
            if int(vk_id) in members:
                members[int(vk_id)]["banners"].add(code)
    return list(members.values())


async def count_orphan_memberships(vk_id: int) -> int:
    """Сколько у родственника битых членств: ряды в clan_members, где клан
    (на который они ссылаются) уже удалён. Такие ряды роняли создание братчины
    из-за UNIQUE constraint failed: clan_members.vk_id."""
    async with _session() as db:
        cur = await db.execute(
            "SELECT COUNT(*) FROM clan_members m"
            " WHERE m.vk_id = ? AND NOT EXISTS (SELECT 1 FROM clans c WHERE c.id = m.clan_id)",
            (vk_id,),
        )
        row = await cur.fetchone()
        return int(row[0]) if row else 0


async def cleanup_orphan_memberships(vk_id: int) -> int:
    """Удалить все битые членства игрока (сослаться на несуществующий клан).
    Возвращает число удалённых рядов."""
    async with _session() as db:
        cur = await db.execute(
            "DELETE FROM clan_members WHERE vk_id = ?"
            " AND NOT EXISTS (SELECT 1 FROM clans c WHERE c.id = clan_members.clan_id)",
            (vk_id,),
        )
        await db.commit()
        return cur.rowcount or 0


async def cleanup_all_orphan_memberships() -> int:
    """Глобальная очистка осиротевших членств по всей БД (ряды из clan_members,
    ссылающиеся на несуществующий клан). Вызывается при старте бота, чтобы битые
    записи не накапливались и не роняли создание/вступление в братчину."""
    async with _session() as db:
        cur = await db.execute(
            "DELETE FROM clan_members"
            " WHERE NOT EXISTS (SELECT 1 FROM clans c WHERE c.id = clan_members.clan_id)"
        )
        await db.commit()
        return cur.rowcount or 0


async def clan_store_room(clan_id: int, res: dict) -> dict:
    """Сколько ещё влезет в казну по каждому ресурсу.

    Потолок один на все ресурсы (`game.keep.clan_store_cap`): вместимость
    кладовой без склада 20 000 каждого, со складом — больше.
    """
    from game.keep import clan_store_cap

    res = {r: int(v) for r, v in (res or {}).items() if int(v) > 0}
    clan = await get_clan(int(clan_id))
    if not res or clan is None:
        return {}
    clan = dict(clan)
    cap = clan_store_cap(await get_keep_built(int(clan_id)))
    return {r: max(0, cap - int(clan.get(r) or 0)) for r in res}


async def clan_receive(clan_id: int, res: dict) -> dict:
    """Кладёт добро в казну братчины, не переполняя её. Возвращает принятое.

    Потолок считает сама база (`MIN(столбец + ?, потолок)`) — иначе два каравана,
    пришедшие в один тик, перепрыгнули бы через него вдвоём. Сколько на самом
    деле легло — видно по остатку: лишнее не пропадает, а отдаётся тому, кто звал.
    """
    from game.keep import clan_store_cap
    from game.market import RESOURCE_NAMES

    res = {r: int(v) for r, v in (res or {}).items()
           if r in RESOURCE_NAMES and int(v) > 0}
    if not res:
        return {}
    cap = clan_store_cap(await get_keep_built(int(clan_id)))
    taken: dict = {}
    async with _session(isolation_level=None) as db:
        await db.execute("BEGIN IMMEDIATE")
        try:
            for r, v in res.items():
                cur = await db.execute(
                    "SELECT {0} FROM clans WHERE id = ?".format(r), (clan_id,))
                row = await cur.fetchone()
                if row is None:
                    continue
                fits = max(0, min(int(v), cap - int(row[0] or 0)))
                if fits <= 0:
                    continue
                await db.execute(
                    "UPDATE clans SET {0} = {0} + ? WHERE id = ?".format(r),
                    (fits, clan_id))
                taken[r] = fits
            await db.execute("COMMIT")
        except Exception:
            await db.execute("ROLLBACK")
            raise
    return taken


async def donate_to_clan(vk_id: int, clan_id: int, res: dict) -> dict:
    """Взнос игрока в казну братчины. Возвращает то, что казна приняла.

    Кладовая конечна: списываем ровно то, что в неё влезло, а остаток остаётся
    у игрока — добро не сгорает от того, что сундуки полны. Своё игрок отдаёт
    целиком, как и раньше: взнос больше, чем у него есть, отклоняется, а вот
    кладовая вправе принять меньше, чем он принёс.
    """
    player = await get_player(vk_id)
    if player is None:
        return {}
    res = {r: int(v) for r, v in (res or {}).items() if int(v) > 0}
    if not res or not all(int(player[r] or 0) >= v for r, v in res.items()):
        return {}
    room = await clan_store_room(clan_id, res)
    give = {r: min(v, int(room.get(r, 0))) for r, v in res.items()}
    give = {r: v for r, v in give.items() if v > 0}
    if not give:
        return {}
    if not await spend_resources(vk_id, give, kind="clan",
                                note="в казну братчины"):
        return {}
    taken = await clan_receive(clan_id, give)
    back = {r: v - int(taken.get(r, 0)) for r, v in give.items()
            if v - int(taken.get(r, 0)) > 0}
    if back:
        # Между проверкой места и записью казна могла наполниться: возвращаем.
        await apply_loot(vk_id, back, kind="clan", note="кладовая приняла не всё")
    return taken


async def loot_clan(clan_id: int, res: dict) -> dict:
    """Забирает из казны братчины, сколько в ней есть. Возвращает взятое.

    Штурм считает добычу по казне на момент боя, а между счётом и грабежом
    казна могла уйти на стройку. Поэтому списание идёт заявкой под замком, а
    что взять не удалось — то и не берётся: казна не уходит в минус, и добыча
    не берётся из воздуха.
    """
    from game.market import RESOURCE_NAMES
    res = {r: int(v) for r, v in (res or {}).items()
           if r in RESOURCE_NAMES and int(v) > 0}
    if not res:
        return {}
    taken: dict = {}
    async with _session(isolation_level=None) as db:
        await db.execute("BEGIN IMMEDIATE")
        try:
            for r, v in res.items():
                cur = await db.execute(
                    "UPDATE clans SET {0} = {0} - ? WHERE id = ? AND {0} >= ?".format(r),
                    (v, clan_id, v),
                )
                if cur.rowcount:
                    taken[r] = v
                    continue
                # Взяли меньше, чем просили: добираем остаток казны.
                cur = await db.execute("SELECT {0} FROM clans WHERE id = ?".format(r),
                                       (clan_id,))
                row = await cur.fetchone()
                left = int((row or [0])[0] or 0)
                if left > 0:
                    await db.execute(
                        "UPDATE clans SET {0} = 0 WHERE id = ? AND {0} = ?".format(r),
                        (clan_id, left),
                    )
                    taken[r] = left
            await db.execute("COMMIT")
        except Exception:
            await db.execute("ROLLBACK")
            raise
    return taken


async def clan_add_gift(clan_id: int, res: dict, vk_id: int | None = None,
                        note: str | None = None) -> dict:
    """Принимает дар в казну братчины: добро уже доехало, списывать нечего.

    Возвращает то, что не влезло в кладовую: дар списан у гостя ещё на отправке,
    и о потере ему нужно сказать словом, а не молчанием.
    """
    from game.market import RESOURCE_NAMES

    res = {r: int(v) for r, v in (res or {}).items()
           if r in RESOURCE_NAMES and int(v) > 0}
    if not res:
        return {}
    taken = await clan_receive(clan_id, res)
    for r, v in taken.items():
        await log_treasury(clan_id, "gift", vk_id, None, r, v, note)
    return {r: v - int(taken.get(r, 0)) for r, v in res.items()
            if v - int(taken.get(r, 0)) > 0}


async def clan_payout(clan_id: int, vk_id: int, res: dict) -> bool:
    """Выдаёт ресурсы из казны участнику. Возвращает False, если не хватает.

    Списание — заявка под замком (`BEGIN IMMEDIATE`) с условием `>= ?`: раньше
    остаток читался отдельно, а писался без проверки, и два распоряжения разом
    могли выдать одну и ту же казну дважды и увести её в минус.
    """
    from game.market import RESOURCE_NAMES
    res = {r: int(v) for r, v in (res or {}).items()
           if r in RESOURCE_NAMES and int(v) > 0}
    if not res:
        return False
    async with _session(isolation_level=None) as db:
        await db.execute("BEGIN IMMEDIATE")
        try:
            for r, v in res.items():
                cur = await db.execute(
                    "UPDATE clans SET {} = {} - ? WHERE id = ? AND {} >= ?".format(r, r, r),
                    (v, clan_id, v),
                )
                if cur.rowcount == 0:
                    await db.execute("ROLLBACK")
                    return False
            await db.execute("COMMIT")
        except Exception:
            await db.execute("ROLLBACK")
            raise
    # Из казны возвращается уже добытое серебро — славы за него второй раз нет.
    await apply_loot(vk_id, res, silver_is_earned=False, kind="clan",
                     note="выдача из казны братчины")
    return True


async def clan_spend_silver(clan_id: int, amount: int) -> bool:
    """Списывает серебро из казны (свитки для всей братчины).

    Заявка одним `UPDATE … WHERE silver >= ?`: два свитка разом не уйдут
    в минус — второй получит отказ.
    """
    async with _session() as db:
        cur = await db.execute(
            "UPDATE clans SET silver = silver - ? WHERE id = ? AND silver >= ?",
            (int(amount), clan_id, int(amount)),
        )
        await db.commit()
        return cur.rowcount > 0


async def log_treasury(clan_id: int, kind: str, vk_id: int | None = None,
                       target_vk_id: int | None = None, resource: str | None = None,
                       amount: int | None = None, note: str | None = None) -> None:
    """Запись в журнал казны: donate/payout/scroll/tithe."""
    async with _session() as db:
        await db.execute(
            "INSERT INTO clan_treasury_log (clan_id, ts, kind, vk_id, target_vk_id, resource, amount, note)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (clan_id, int(time.time()), kind, vk_id, target_vk_id, resource, amount, note),
        )
        await db.commit()


async def get_treasury_log(clan_id: int, limit: int = 30) -> list:
    """Последние операции казны с именами участников, новые первыми."""
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT l.*, p1.name AS actor_name, p2.name AS target_name"
            " FROM clan_treasury_log l"
            " LEFT JOIN players p1 ON p1.vk_id = l.vk_id"
            " LEFT JOIN players p2 ON p2.vk_id = l.target_vk_id"
            " WHERE l.clan_id = ? ORDER BY l.id DESC LIMIT ?",
            (clan_id, limit),
        )
        return [dict(r) for r in await cur.fetchall()]


async def prune_treasury_tithe(cutoff: int, apply: bool = True) -> int:
    """Старая десятина в журнале казны братчины — по сроку из `game.janitor`.

    Десятина — единственная запись журнала, которая пишется десятками в час
    (каждый род каждого грабежа — своя строка), а нужна только суточной сводке
    (`get_clan_tithe_days`). Вклады, выдачи и свитки не трогаются никогда: по
    ним считают, кто чем помог братчине. Без `apply` только считает.
    """
    async with _session() as db:
        if not apply:
            cur = await db.execute(
                "SELECT COUNT(*) FROM clan_treasury_log WHERE kind = 'tithe' AND ts < ?",
                (int(cutoff),),
            )
            row = await cur.fetchone()
            return int(row[0] or 0) if row else 0
        cur = await db.execute(
            "DELETE FROM clan_treasury_log WHERE kind = 'tithe' AND ts < ?",
            (int(cutoff),),
        )
        await db.commit()
        return int(cur.rowcount or 0)


async def get_treasury_ops(clan_id: int, limit: int = 30) -> list:
    """Журнал казны без десятины: вклады, выдачи и свитки — новые первыми.

    Десятина идёт отдельной сводкой по дням (`get_clan_tithe_days`): построчно
    она топила всё важное — каждый род каждого грабежа давал свою запись, и из
    тридцати строк журнала двадцать девять были ею.
    """
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT l.*, p1.name AS actor_name, p2.name AS target_name"
            " FROM clan_treasury_log l"
            " LEFT JOIN players p1 ON p1.vk_id = l.vk_id"
            " LEFT JOIN players p2 ON p2.vk_id = l.target_vk_id"
            " WHERE l.clan_id = ? AND l.kind <> 'tithe'"
            " ORDER BY l.id DESC LIMIT ?",
            (clan_id, limit),
        )
        return [dict(r) for r in await cur.fetchall()]


async def get_clan_tithe_days(clan_id: int, days: int = 7) -> list:
    """Десятина казны, свёрнутая по дням: день, игрок, род, сколько принёс.

    Считает саму базу, а не экран: за месяц одна только десятина дала тысячи
    записей, и тащить их в память, чтобы сложить, незачем.
    """
    since = int(time.time()) - max(1, int(days)) * 86400
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT l.vk_id AS vk_id, l.resource AS resource,"
            " SUM(l.amount) AS total, MAX(l.ts) AS last_ts,"
            " date(l.ts, 'unixepoch', 'localtime') AS day, p.name AS actor_name"
            " FROM clan_treasury_log l"
            " LEFT JOIN players p ON p.vk_id = l.vk_id"
            " WHERE l.clan_id = ? AND l.kind = 'tithe' AND l.ts >= ?"
            " GROUP BY day, l.vk_id, l.resource"
            " ORDER BY day DESC, total DESC",
            (clan_id, since),
        )
        return [dict(r) for r in await cur.fetchall()]


async def disband_clan(clan_id: int) -> None:
    async with _session() as db:
        await db.execute("DELETE FROM clan_members WHERE clan_id = ?", (clan_id,))
        await db.execute("DELETE FROM clan_diplomacy WHERE clan_a = ? OR clan_b = ?", (clan_id, clan_id))
        # Крепость братчины уходит вместе с братчиной: иначе на карте остаётся
        # клетка, которую никто не может ни занять, ни снести.
        await db.execute("DELETE FROM clan_keeps WHERE clan_id = ?", (clan_id,))
        await db.execute("DELETE FROM clan_keep_contrib WHERE clan_id = ?", (clan_id,))
        await db.execute("DELETE FROM clan_keep_techs WHERE clan_id = ?", (clan_id,))
        await db.execute("DELETE FROM clan_keep_built WHERE clan_id = ?", (clan_id,))
        await db.execute("DELETE FROM clans WHERE id = ?", (clan_id,))
        await db.commit()


# --- Замок братчины (game.keep) ---


async def get_keep(clan_id: int):
    """Крепость братчины или None."""
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM clan_keeps WHERE clan_id = ?", (clan_id,))
        return await cur.fetchone()


async def get_all_keeps() -> list:
    """Все крепости мира: нужны при выборе клетки под новую."""
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT clan_id, name, x, y, level FROM clan_keeps")
        return [dict(r) for r in await cur.fetchall()]


async def get_keeps_in_area(x0: int, y0: int, x1: int, y1: int) -> list:
    """Крепости братчин в кадре карты — с именем братчины для карточки."""
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT k.clan_id, k.name, k.x, k.y, k.level,"
            " k.science_points, c.name AS clan_name"
            " FROM clan_keeps k LEFT JOIN clans c ON c.id = k.clan_id"
            " WHERE k.x BETWEEN ? AND ? AND k.y BETWEEN ? AND ?",
            (int(x0), int(x1), int(y0), int(y1)))
        return [dict(r) for r in await cur.fetchall()]


async def get_keep_at(x: int, y: int):
    """Крепость в этой клетке или None — одной строкой с именем братчины."""
    rows = await get_keeps_in_area(x, y, x, y)
    return rows[0] if rows else None


async def create_keep(clan_id: int, name: str, x: int, y: int, now: int) -> bool:
    """Ставит Заставу. False — если у братчины крепость уже есть.

    Клетка проверяется набором проверок в `game.keep.place_problem`, но
    окончательное слово за вставкой: `clan_id` — ключ, а повторная Застава
    от той же братчины падает на конфликте, а не заводит вторую.
    """
    async with _session() as db:
        try:
            await db.execute(
                "INSERT INTO clan_keeps (clan_id, name, x, y, level, founded_at)"
                " VALUES (?, ?, ?, ?, 1, ?)",
                (clan_id, name, int(x), int(y), int(now)),
            )
            await db.commit()
        except Exception:
            return False
    return True


async def keep_contrib_add(clan_id: int, vk_id: int, amount: float, cap: int) -> float:
    """Кладёт очки в Скрижаль под потолок ступени. Возвращает принятое число.

    Потолок — часть замысла: он заставляет братчину тратить собранное, а не
    копить на будущее. Приняли меньше, чем несли, — остаток вернёт экран.
    """
    amount = float(amount)
    if amount <= 0:
        return 0.0
    async with _session(isolation_level=None) as db:
        await db.execute("BEGIN IMMEDIATE")
        try:
            cur = await db.execute(
                "SELECT science_points FROM clan_keeps WHERE clan_id = ?", (clan_id,))
            row = await cur.fetchone()
            if row is None:
                await db.execute("ROLLBACK")
                return 0.0
            room = max(0.0, float(cap) - float(row[0] or 0))
            taken = min(amount, room)
            if taken <= 0:
                await db.execute("ROLLBACK")
                return 0.0
            await db.execute(
                "UPDATE clan_keeps SET science_points = science_points + ? WHERE clan_id = ?",
                (taken, clan_id))
            await db.execute(
                "INSERT INTO clan_keep_contrib (clan_id, vk_id, amount) VALUES (?, ?, ?)"
                " ON CONFLICT(clan_id, vk_id) DO UPDATE SET amount = amount + ?",
                (clan_id, vk_id, taken, taken))
            await db.execute("COMMIT")
        except Exception:
            await db.execute("ROLLBACK")
            raise
    return taken


async def get_keep_contrib(clan_id: int, limit: int = 30) -> list:
    """Кто сколько положил в Скрижаль: [{vk_id, amount, name}], больше впереди."""
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT c.vk_id, c.amount, p.name FROM clan_keep_contrib c"
            " LEFT JOIN players p ON p.vk_id = c.vk_id"
            " WHERE c.clan_id = ? ORDER BY c.amount DESC LIMIT ?",
            (clan_id, limit))
        return [dict(r) for r in await cur.fetchall()]


async def get_keep_techs(clan_id: int) -> set:
    """Что братчина изучила в Скрижали (право строить)."""
    async with _session() as db:
        cur = await db.execute(
            "SELECT code FROM clan_keep_techs WHERE clan_id = ?", (clan_id,))
        return {r[0] for r in await cur.fetchall()}


async def get_keep_built(clan_id: int) -> dict:
    """Что братчина отстроила как {код: уровень} — отсюда идут бонусы."""
    async with _session() as db:
        cur = await db.execute(
            "SELECT code, level FROM clan_keep_built WHERE clan_id = ?", (clan_id,))
        return {r[0]: int(r[1] or 1) for r in await cur.fetchall()}


async def keep_bonuses(vk_id: int) -> dict:
    """Что даёт игроку крепость его братчины — одной заявкой.

    Считается на каждом тике игрока (наука братчины и пошлина торгового
    двора), поэтому не пятью запросами, а одним: членство и крепость одним
    JOIN, отстроенные дела — подзапросами по коду и уровню.
    """
    from game.keep import march_bonus, recon_bonus, science_bonus, trade_income

    async with _session() as db:
        cur = await db.execute(
            "SELECT k.level, k.clan_id,"
            " (SELECT level FROM clan_keep_built t WHERE t.clan_id = k.clan_id"
            "  AND t.code = 'knizhnaya_palata') AS palata,"
            " (SELECT level FROM clan_keep_built t WHERE t.clan_id = k.clan_id"
            "  AND t.code = 'storozhevaya_cherta') AS cherta,"
            " (SELECT level FROM clan_keep_built t WHERE t.clan_id = k.clan_id"
            "  AND t.code = 'trakt') AS trakt,"
            " (SELECT level FROM clan_keep_built t WHERE t.clan_id = k.clan_id"
            "  AND t.code = 'torgovy_dvor') AS torg"
            " FROM clan_members m JOIN clan_keeps k ON k.clan_id = m.clan_id"
            " WHERE m.vk_id = ?",
            (vk_id,))
        row = await cur.fetchone()
    if row is None:
        return {"science": 0.0, "recon": 1.0, "march": 0.0, "trade": {},
                "clan_id": None}
    built = {code: level for code, level in (("knizhnaya_palata", row[2]),
                                             ("storozhevaya_cherta", row[3]),
                                             ("trakt", row[4]),
                                             ("torgovy_dvor", row[5])) if level}
    return {"science": science_bonus(built), "recon": recon_bonus(built),
            "march": march_bonus(built), "trade": trade_income(built),
            "clan_id": int(row[1])}


async def start_keep_research(clan_id: int, code: str, sp: float, ready_at: int) -> bool:
    """Начинает **исследование**: списывает очки Скрижали и ставит срок.

    Заявка одним `UPDATE … WHERE tech_code IS NULL AND science_points >= ?`:
    два распоряжения разом не уведут Скрижаль в минус и не начнут два дела
    вместо одного. Исследование лишь открывает право строить — само добро
    братчина возит потом, за ресурсы казны.
    """
    async with _session() as db:
        cur = await db.execute(
            "UPDATE clan_keeps SET science_points = science_points - ?,"
            " tech_code = ?, tech_ready_at = ?"
            " WHERE clan_id = ? AND tech_code IS NULL AND science_points >= ?",
            (float(sp), code, int(ready_at), clan_id, float(sp)))
        await db.commit()
        return cur.rowcount > 0


async def finish_keep_researches_due(now: int, clan_id: int | None = None) -> list:
    """Закрывает созревшие исследования. Возвращает [(clan_id, code)].

    Дело забирает заявка под замком (`BEGIN IMMEDIATE` + пометка «забрано»):
    её закрывают двое — фоновый задачник и ленивая проверка на экране крепости.

    `RETURNING` здесь не годится: он отдаёт уже новые значения, и код дела
    в нём теряется (его же и обнуляем). Поэтому сначала читаем под замком,
    потом помечаем забранным — второй читатель того же уже не увидит.
    """
    out = []
    async with _session(isolation_level=None) as db:
        await db.execute("BEGIN IMMEDIATE")
        try:
            db.row_factory = aiosqlite.Row
            sql = ("SELECT clan_id, tech_code FROM clan_keeps"
                   " WHERE tech_code IS NOT NULL AND tech_ready_at > 0"
                   " AND tech_ready_at <= ?")
            params: tuple = (int(now),)
            if clan_id is not None:
                sql += " AND clan_id = ?"
                params = (int(now), int(clan_id))
            cur = await db.execute(sql, params)
            rows = [dict(r) for r in await cur.fetchall()]
            for r in rows:
                code = r["tech_code"]
                await db.execute(
                    "UPDATE clan_keeps SET tech_code = NULL, tech_ready_at = 0"
                    " WHERE clan_id = ? AND tech_code = ?",
                    (r["clan_id"], code))
                await db.execute(
                    "INSERT OR IGNORE INTO clan_keep_techs (clan_id, code, learned_at)"
                    " VALUES (?, ?, ?)", (r["clan_id"], code, int(now)))
                out.append((int(r["clan_id"]), code))
            await db.execute("COMMIT")
        except Exception:
            await db.execute("ROLLBACK")
            raise
    return out


async def start_keep_build(clan_id: int, code: str, cost: dict, ready_at: int,
                          level: int = 0) -> bool:
    """Начинает **стройку**: берёт ресурсы из казны братчины и ставит срок.

    Тут стерегутся две беды разом: казна не уйдёт в минус и не пойдёт вторая
    стройка вместо первой. Расход и заявка — одним `UPDATE` с условиями
    (`build_code IS NULL` плюс каждое `столбец >= цена`), а если хоть одно
    условие не сошлось — ни одна строка не тронута.
    """
    cols = [c for c in ("gold", "wood", "grain", "stone", "iron") if c in cost]
    if not cols:
        return False
    takes = ", ".join("{0} = {0} - ?".format(c) for c in cols)
    guards = " AND ".join("{} >= ?".format(c) for c in cols)
    async with _session() as db:
        # Заявку берём первой и держим всё одной сделкой: если казны не хватит,
        # откат снимет и заявку, а не оставит висящую стройку без оплаты.
        cur = await db.execute(
            "UPDATE clan_keeps SET build_code = ?, build_ready_at = ?, build_level = ?"
            " WHERE clan_id = ? AND build_code IS NULL",
            (code, int(ready_at), int(level), clan_id))
        if cur.rowcount <= 0:
            await db.rollback()
            return False
        cur = await db.execute(
            "UPDATE clans SET {} WHERE id = ? AND {}".format(takes, guards),
            [int(cost[c]) for c in cols] + [clan_id] + [int(cost[c]) for c in cols])
        if cur.rowcount <= 0:
            await db.rollback()
            return False
        await db.commit()
    return True


async def finish_keep_builds_due(now: int, clan_id: int | None = None) -> list:
    """Закрывает созревшие стройки. Возвращает [(clan_id, code, level)].

    Стройка ступени поднимает уровень крепости; стройка общего дела ложится
    в `clan_keep_built` — оттуда идут бонусы. Заявка та же, под замком.
    """
    from game.keep import MAX_LEVEL, TECH_BY_CODE

    out = []
    async with _session(isolation_level=None) as db:
        await db.execute("BEGIN IMMEDIATE")
        try:
            db.row_factory = aiosqlite.Row
            sql = ("SELECT clan_id, build_code, level, build_level FROM clan_keeps"
                   " WHERE build_code IS NOT NULL AND build_ready_at > 0"
                   " AND build_ready_at <= ?")
            params: tuple = (int(now),)
            if clan_id is not None:
                sql += " AND clan_id = ?"
                params = (int(now), int(clan_id))
            cur = await db.execute(sql, params)
            rows = [dict(r) for r in await cur.fetchall()]
            for r in rows:
                code = r["build_code"]
                level = int(r["level"] or 1)
                built_level = int(r["build_level"] or 0)
                await db.execute(
                    "UPDATE clan_keeps SET build_code = NULL, build_ready_at = 0,"
                    " build_level = 0 WHERE clan_id = ? AND build_code = ?",
                    (r["clan_id"], code))
                tech = TECH_BY_CODE.get(code)
                if tech and tech.raises:
                    level = min(MAX_LEVEL, max(level, int(tech.raises)))
                    await db.execute(
                        "UPDATE clan_keeps SET level = ? WHERE clan_id = ?",
                        (level, r["clan_id"]))
                else:
                    # Здание растёт уровнями: пишем тот, что достраивали.
                    level = max(1, built_level)
                    await db.execute(
                        "INSERT INTO clan_keep_built (clan_id, code, level, built_at)"
                        " VALUES (?, ?, ?, ?)"
                        " ON CONFLICT(clan_id, code) DO UPDATE SET level = ?,"
                        " built_at = ?",
                        (r["clan_id"], code, level, int(now), level, int(now)))
                out.append((int(r["clan_id"]), code, level))
            await db.execute("COMMIT")
        except Exception:
            await db.execute("ROLLBACK")
            raise
    return out


# --- Дипломатия братчин ---


def _diplo_pair(a: int, b: int) -> tuple:
    return (min(int(a), int(b)), max(int(a), int(b)))


async def get_clan_by_name_ci(name: str):
    """Поиск братчины без учёта регистра (SQLite LOWER не умеет кириллицу)."""
    name = (name or "").strip().lower()
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM clans")
        rows = await cur.fetchall()
    for r in rows:
        if (r["name"] or "").lower() == name:
            return r
    return None


async def get_clan_wars(clan_id: int) -> list:
    """Братчины, с которыми у клана объявлена война (для экрана «Бонусы»)."""
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT c.id, c.name FROM clan_diplomacy d JOIN clans c ON "
            "c.id = CASE WHEN d.clan_a = ? THEN d.clan_b ELSE d.clan_a END "
            "WHERE (d.clan_a = ? OR d.clan_b = ?) AND d.kind = 'war'",
            (clan_id, clan_id, clan_id),
        )
        return [dict(r) for r in await cur.fetchall()]


async def get_diplomacy(clan_a: int, clan_b: int):
    """Отношения между братчинами: строка с kind или None."""
    a, b = _diplo_pair(clan_a, clan_b)
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT * FROM clan_diplomacy WHERE clan_a = ? AND clan_b = ?", (a, b))
        row = await cur.fetchone()
        return dict(row) if row else None


async def set_diplomacy(clan_a: int, clan_b: int, kind: str, requested_by: int = 0) -> None:
    """Записывает отношения (alliance_request/alliance/war); война снимает союз."""
    a, b = _diplo_pair(clan_a, clan_b)
    if kind == "war":
        async with _session() as db:
            await db.execute(
                "DELETE FROM clan_diplomacy WHERE clan_a = ? AND clan_b = ?", (a, b))
            await db.commit()
    async with _session() as db:
        await db.execute(
            "INSERT OR REPLACE INTO clan_diplomacy (clan_a, clan_b, kind, requested_by, created_at)"
            " VALUES (?, ?, ?, ?, ?)",
            (a, b, kind, requested_by, int(time.time())))
        await db.commit()


async def remove_diplomacy(clan_a: int, clan_b: int) -> None:
    a, b = _diplo_pair(clan_a, clan_b)
    async with _session() as db:
        await db.execute(
            "DELETE FROM clan_diplomacy WHERE clan_a = ? AND clan_b = ?", (a, b))
        await db.commit()


async def diplomacy_list(clan_id: int) -> list:
    """Связи братчины: [{other_id, name, kind, requested_by}] (войны и союзы первыми)."""
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT d.kind, d.requested_by, c.id AS other_id, c.name"
            " FROM clan_diplomacy d JOIN clans c ON c.id = CASE"
            " WHEN d.clan_a = ? THEN d.clan_b ELSE d.clan_a END"
            " WHERE d.clan_a = ? OR d.clan_b = ?"
            " ORDER BY CASE d.kind WHEN 'war' THEN 0 WHEN 'alliance' THEN 1 ELSE 2 END, c.name",
            (clan_id, clan_id, clan_id))
        return [dict(r) for r in await cur.fetchall()]


async def get_buff_until(vk_id: int, code: str) -> int | None:
    async with _session() as db:
        cur = await db.execute(
            "SELECT until FROM buffs WHERE vk_id = ? AND code = ?", (vk_id, code)
        )
        row = await cur.fetchone()
        return row[0] if row else None


async def set_buff(vk_id: int, code: str, until: int) -> None:
    async with _session() as db:
        await db.execute(
            "INSERT INTO buffs (vk_id, code, until) VALUES (?, ?, ?)"
            " ON CONFLICT(vk_id, code) DO UPDATE SET until = ?",
            (vk_id, code, until, until),
        )
        await db.commit()


async def buy_buff(vk_id: int, code: str, cost: int, hours: int, now: int,
                   max_hours: int | None = None) -> str:
    """Покупка свитка: «уже действует» (пора заканчивать срок), «полно», «poor» или «ok».

    Свиток можно брать впрок: каждый купленный срок добавляется к уже
    действующему, пока запас не дошёл до потолка (`max_hours` — неделя). Так
    игрок закупается на неделю вперёд, а не ждёт, пока баф истечёт.

    Проверка, списание серебра и выдача усиления — под одним замком
    (`BEGIN IMMEDIATE`): два нажатия разом не оплатят один срок дважды и не
    увели запас сверх потолка.
    """
    step = max(1, int(hours)) * 3600
    limit = int(max_hours) * 3600 if max_hours else None
    async with _session(isolation_level=None) as db:
        await db.execute("BEGIN IMMEDIATE")
        try:
            cur = await db.execute(
                "SELECT until FROM buffs WHERE vk_id = ? AND code = ?", (vk_id, code))
            row = await cur.fetchone()
            until = max(int(now), int(row[0])) if row is not None else int(now)
            if limit is not None and until + step > int(now) + limit:
                await db.execute("ROLLBACK")
                return "full"
            cur = await db.execute(
                "UPDATE players SET silver = silver - ? WHERE vk_id = ? AND silver >= ?",
                (int(cost), vk_id, int(cost)),
            )
            if cur.rowcount == 0:
                await db.execute("ROLLBACK")
                return "poor"
            await db.execute(
                "INSERT INTO buffs (vk_id, code, until) VALUES (?, ?, ?)"
                " ON CONFLICT(vk_id, code) DO UPDATE SET until = ?",
                (vk_id, code, until + step, until + step),
            )
            await db.execute("COMMIT")
        except Exception:
            await db.execute("ROLLBACK")
            raise
    return "ok"


async def buy_decree(vk_id: int, code: str, cost: int, hours: int, now: int,
                     max_hours: int | None = None) -> str:
    """Указ «Учёного двора» за очки науки: «ok», «busy», «full» или «poor».

    Разом держится не больше одного указа: пока один идёт, второй не берут
    («busy»). Тот же указ можно взять впрок — срок ложится к действующему,
    пока запас не дошёл до `max_hours` («full»). Очки уходят насовсем.

    Проверка, списание очков и выдача указа — под одним замком
    (`BEGIN IMMEDIATE`): два нажатия разом не оплатят один срок дважды и не
    заведут второй указ поверх первого. Очки списываются условием
    `science_points >= ?`, поэтому в минус они не уходят никогда.

    Код указа в таблице усилений — с префиксом (`game.decrees.buff_code`):
    свитки и указы живут в одной таблице, но не путаются.
    """
    from game.decrees import DECREE_PREFIX

    step = max(1, int(hours)) * 3600
    limit = int(max_hours) * 3600 if max_hours else None
    full_code = DECREE_PREFIX + code
    async with _session(isolation_level=None) as db:
        await db.execute("BEGIN IMMEDIATE")
        try:
            cur = await db.execute(
                "SELECT code, until FROM buffs WHERE vk_id = ? AND code LIKE ?",
                (vk_id, DECREE_PREFIX + "%"),
            )
            held = {str(r[0]): int(r[1]) for r in await cur.fetchall()
                    if int(r[1]) > int(now)}
            if any(c != full_code for c in held):
                await db.execute("ROLLBACK")
                return "busy"
            until = max(int(now), held.get(full_code, 0))
            if limit is not None and until + step > int(now) + limit:
                await db.execute("ROLLBACK")
                return "full"
            cur = await db.execute(
                "UPDATE players SET science_points = science_points - ?"
                " WHERE vk_id = ? AND science_points >= ?",
                (int(cost), vk_id, int(cost)),
            )
            if cur.rowcount == 0:
                await db.execute("ROLLBACK")
                return "poor"
            await db.execute(
                "INSERT INTO buffs (vk_id, code, until) VALUES (?, ?, ?)"
                " ON CONFLICT(vk_id, code) DO UPDATE SET until = ?",
                (vk_id, full_code, until + step, until + step),
            )
            await db.execute("COMMIT")
        except Exception:
            await db.execute("ROLLBACK")
            raise
    return "ok"


async def get_active_buffs(vk_id: int) -> dict:
    async with _session() as db:
        cur = await db.execute(
            "SELECT code, until FROM buffs WHERE vk_id = ? AND until > ?",
            (vk_id, int(time.time())),
        )
        return {r[0]: r[1] for r in await cur.fetchall()}


async def add_win(vk_id: int) -> None:
    async with _session() as db:
        await db.execute(
            "UPDATE players SET wins = wins + 1 WHERE vk_id = ?", (vk_id,)
        )
        await db.commit()


# ──────────────────────────── Витязи ────────────────────────────


async def get_heroes_by_ref(vk_id: int, busy_ref: str) -> list:
    """Витязи игрока, привязанные к конкретному походу/сбору/гарнизону."""
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT * FROM heroes WHERE vk_id = ? AND busy_ref = ?", (vk_id, busy_ref)
        )
        return [dict(r) for r in await cur.fetchall()]


async def get_heroes(vk_id: int) -> list:
    """Все витязи игрока: [{vk_id, code, state, busy_ref, wounded_until, dead}]."""
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT * FROM heroes WHERE vk_id = ? ORDER BY code", (vk_id,)
        )
        return [dict(r) for r in await cur.fetchall()]


async def get_hero(vk_id: int, code: str) -> dict | None:
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT * FROM heroes WHERE vk_id = ? AND code = ?", (vk_id, code)
        )
        row = await cur.fetchone()
        return dict(row) if row else None


async def unlock_hero(vk_id: int, code: str) -> bool:
    """Открывает витязя (INSERT OR IGNORE): один витязь на род на игрока."""
    async with _session() as db:
        cur = await db.execute(
            "INSERT OR IGNORE INTO heroes (vk_id, code) VALUES (?, ?)",
            (vk_id, code),
        )
        await db.commit()
        return cur.rowcount > 0


async def add_win_battles(vk_id: int, slots: list) -> None:
    """Начисляет победы по родам: {"melee": 3, "carrier": 1, ...}.

    Счётчики — JSON в строке игрока: два боя разом (игрок и бьёт, и обороняется)
    читали его вместе и теряли чужую запись. Теперь чтение и запись — под замком.
    """
    if not slots:
        return
    async with _session(isolation_level=None) as db:
        await db.execute("BEGIN IMMEDIATE")
        try:
            cur = await db.execute(
                "SELECT win_battles_json FROM players WHERE vk_id = ?", (vk_id,)
            )
            row = await cur.fetchone()
            data = json.loads(row[0]) if row and row[0] else {}
            for s in slots:
                data[s] = data.get(s, 0) + 1
            await db.execute(
                "UPDATE players SET win_battles_json = ? WHERE vk_id = ?",
                (json.dumps(data), vk_id),
            )
            await db.execute("COMMIT")
        except Exception:
            await db.execute("ROLLBACK")
            raise


async def get_win_battles(vk_id: int) -> dict:
    async with _session() as db:
        cur = await db.execute(
            "SELECT win_battles_json FROM players WHERE vk_id = ?", (vk_id,)
        )
        row = await cur.fetchone()
        return json.loads(row[0]) if row and row[0] else {}


async def add_hero_deeds(vk_id: int, keys: list) -> None:
    """Начисляет счётчики подвигов, которые не сводятся к победам.

    Например, "mercenary_strike" — каждый бой, где наёмники пошли в первую
    атаку, независимо от исхода: победа не нужна, важно, что водил.
    """
    if not keys:
        return
    async with _session(isolation_level=None) as db:
        await db.execute("BEGIN IMMEDIATE")
        try:
            cur = await db.execute(
                "SELECT hero_deeds_json FROM players WHERE vk_id = ?", (vk_id,)
            )
            row = await cur.fetchone()
            data = json.loads(row[0]) if row and row[0] else {}
            for k in keys:
                data[k] = data.get(k, 0) + 1
            await db.execute(
                "UPDATE players SET hero_deeds_json = ? WHERE vk_id = ?",
                (json.dumps(data), vk_id),
            )
            await db.execute("COMMIT")
        except Exception:
            await db.execute("ROLLBACK")
            raise


async def get_hero_deeds(vk_id: int) -> dict:
    """Счётчики подвигов игрока: {"mercenary_strike": 7, ...}."""
    async with _session() as db:
        cur = await db.execute(
            "SELECT hero_deeds_json FROM players WHERE vk_id = ?", (vk_id,)
        )
        row = await cur.fetchone()
        return json.loads(row[0]) if row and row[0] else {}


async def bind_heroes(vk_id: int, busy_ref: str, codes: list) -> None:
    """Привязывает витязей к походу/сбору/гарнизону: state=busy_ref.

    busy_ref вида "march:<id>", "rally:<clan_id>", "garrison:<id>".
    Витязь, уже занятый другим делом (state != 'home'), не перепривязывается.
    """
    if not codes:
        return
    async with _session() as db:
        placeholders = ",".join("?" for _ in codes)
        await db.execute(
            "UPDATE heroes SET state = ?, busy_ref = ? "
            "WHERE vk_id = ? AND code IN ({}) AND state = 'home'".format(placeholders),
            (busy_ref, busy_ref, vk_id, *codes),
        )
        await db.commit()


async def release_heroes_by_ref(vk_id: int, busy_ref: str) -> list:
    """Освобождает витязей по ссылке (поход/сбор/гарнизон разрешился).

    Возвращает коды освобождённых — для ранения при поражении.
    """
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT code FROM heroes WHERE vk_id = ? AND busy_ref = ?",
            (vk_id, busy_ref),
        )
        codes = [r["code"] for r in await cur.fetchall()]
        if codes:
            await db.execute(
                "UPDATE heroes SET state = 'home', busy_ref = NULL "
                "WHERE vk_id = ? AND busy_ref = ?",
                (vk_id, busy_ref),
            )
            await db.commit()
        return codes


async def release_heroes_stale() -> list:
    """Страховка от рассинхрона: витязи, чья ссылка уже не существует.

    Свипер зовёт раз в 5 минут; освобождает витязей, привязанных к
    походу/сбору/гарнизону, которых больше нет в БД (краш, сброс).
    Возвращает коды освобождённых (без ранения — исход боя неизвестен).
    """
    freed = []
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT * FROM heroes WHERE state != 'home' AND busy_ref IS NOT NULL"
        )
        for h in await cur.fetchall():
            ref = h["busy_ref"]
            kind, _, id_part = ref.partition(":")
            if kind == "march":
                exist = await db.execute("SELECT 1 FROM marches WHERE id = ?", (int(id_part),))
            elif kind == "garrison":
                exist = await db.execute("SELECT 1 FROM garrisons WHERE id = ?", (int(id_part),))
            elif kind == "rally":
                exist = await db.execute("SELECT 1 FROM rallies WHERE clan_id = ?", (int(id_part),))
            elif kind == "arch_rally":
                exist = await db.execute("SELECT 1 FROM arch_rallies WHERE clan_id = ?", (int(id_part),))
            else:
                continue
            if not await exist.fetchone():
                await db.execute(
                    "UPDATE heroes SET state = 'home', busy_ref = NULL WHERE vk_id = ? AND code = ?",
                    (h["vk_id"], h["code"]),
                )
                freed.append(h["code"])
        await db.commit()
    return freed


async def wound_heroes(vk_id: int, codes: list) -> list:
    """Ранит витязей на 8 часов; раненого повторно — насмерть.

    Возвращает коды павших (для уведомления). Возврат None не используется.
    Срок ранения сокращает «Витяжий устав» — тот же помощник, что читает
    карточка витязя и выкуп.
    """
    if not codes:
        return []
    now = int(time.time())
    wound_for = wound_seconds(await get_sciences(vk_id))
    dead = []
    async with _session() as db:
        for code in codes:
            cur = await db.execute(
                "SELECT wounded_until, dead FROM heroes WHERE vk_id = ? AND code = ?",
                (vk_id, code),
            )
            row = await cur.fetchone()
            if not row:
                continue
            wounded_until, dead_flag = row
            if dead_flag:
                continue
            if wounded_until and wounded_until > now:
                await db.execute(
                    "UPDATE heroes SET dead = 1, state = 'home', busy_ref = NULL "
                    "WHERE vk_id = ? AND code = ?",
                    (vk_id, code),
                )
                dead.append(code)
            else:
                await db.execute(
                    "UPDATE heroes SET wounded_until = ? WHERE vk_id = ? AND code = ?",
                    (now + wound_for, vk_id, code),
                )
        await db.commit()
    return dead


async def heal_heroes_by_win(vk_id: int, codes: list) -> list:
    """Победа с родом витязя сокращает лечение вдвое."""
    if not codes:
        return []
    healed = []
    now = int(time.time())
    async with _session() as db:
        for code in codes:
            cur = await db.execute(
                "SELECT wounded_until FROM heroes WHERE vk_id = ? AND code = ?",
                (vk_id, code),
            )
            row = await cur.fetchone()
            if not row or not row[0]:
                continue
            left = row[0] - now
            if left > 0:
                new_until = now + max(0, left // 2)
                await db.execute(
                    "UPDATE heroes SET wounded_until = ? WHERE vk_id = ? AND code = ?",
                    (new_until, vk_id, code),
                )
                healed.append(code)
        await db.commit()
    return healed


async def ransom_hero(vk_id: int, code: str, cost: int) -> str:
    """Выкуп павшего витязя одной заявкой: сперва сам витязь, потом серебро.

    Результат: ``ok``, ``alive`` (витязь и так в строю), ``missing`` (нет такого
    витязя), ``poor`` (серебра не хватает — витязь остаётся павшим).

    Раньше серебро списывалось до того, как смотрели, пал ли витязь: второе
    нажатие «выкупить» платило за уже выкупленного витязя второй раз. Теперь
    павшего забирает `UPDATE … WHERE dead = 1 RETURNING`, а проигравший гонку
    не платит: его заявка откатывается вместе со списанием.
    """
    cost = max(0, int(cost))
    async with _session() as db:
        await db.execute("BEGIN IMMEDIATE")
        try:
            cur = await db.execute(
                "UPDATE heroes SET dead = 0, wounded_until = NULL,"
                " state = 'home', busy_ref = NULL"
                " WHERE vk_id = ? AND code = ? AND dead = 1 RETURNING code",
                (int(vk_id), code),
            )
            if await cur.fetchone() is None:
                check = await db.execute(
                    "SELECT 1 FROM heroes WHERE vk_id = ? AND code = ?",
                    (int(vk_id), code),
                )
                exists = await check.fetchone() is not None
                await db.rollback()
                return "alive" if exists else "missing"
            if cost:
                cur = await db.execute(
                    "UPDATE players SET silver = silver - ?"
                    " WHERE vk_id = ? AND silver >= ?",
                    (cost, int(vk_id), cost),
                )
                if cur.rowcount == 0:
                    await db.rollback()
                    return "poor"
            await db.commit()
        except Exception:
            await db.rollback()
            raise
    return "ok"


DAILY_REWARDS = [
    {"wood": 200, "stone": 150},
    {"grain": 250},
    {"gold": 150},
    {"iron": 120},
    {"gold": 250, "grain": 150},
    {"stone": 300, "wood": 300},
    {"silver": 1},
]


async def claim_daily(vk_id: int) -> tuple | None:
    """Ежедневная награда. Возвращает (streak, reward) или None, если уже получено.

    День берётся заявкой одним `UPDATE … RETURNING`: сверка идёт по самому
    полю `last_daily`, поэтому два нажатия разом не выдадут награду дважды.
    Раньше день читался отдельным запросом, а писался после выдачи награды —
    в этом окне оба вызова видели «ещё не получено».
    """
    from datetime import date, timedelta

    today = date.today().isoformat()
    yesterday = (date.today() - timedelta(days=1)).isoformat()
    async with _session() as db:
        cur = await db.execute(
            "UPDATE players SET daily_streak ="
            " CASE WHEN last_daily = ? THEN daily_streak + 1 ELSE 1 END,"
            " last_daily = ?"
            " WHERE vk_id = ? AND (last_daily IS NULL OR last_daily != ?)"
            " RETURNING daily_streak",
            (yesterday, today, vk_id, today),
        )
        row = await cur.fetchone()
        if row is None:
            await db.rollback()
            return None
        streak = int(row[0])
        await db.commit()
    reward = DAILY_REWARDS[(streak - 1) % len(DAILY_REWARDS)]
    await apply_loot(vk_id, reward)
    return streak, reward


async def notify_all(text: str) -> int:
    """Вести всем игрокам — для событий, о которых узнаёт весь мир.

    Пишется в те же уведомления, что и личные: у них есть экран «Вести»,
    счётчик непрочитанного и обрезка до сотни записей на игрока.
    """
    ids = await get_players_ids()
    for vk in ids:
        await add_notification(vk, text)
    return len(ids)


async def grant_achievement(vk_id: int, code: str) -> bool:
    async with _session() as db:
        cur = await db.execute(
            "INSERT OR IGNORE INTO achievements (vk_id, code) VALUES (?, ?)",
            (vk_id, code),
        )
        await db.commit()
        return cur.rowcount > 0


async def get_achievements(vk_id: int) -> set:
    async with _session() as db:
        cur = await db.execute(
            "SELECT code FROM achievements WHERE vk_id = ?", (vk_id,)
        )
        return {r[0] for r in await cur.fetchall()}


async def grant_banner(vk_id: int, code: str) -> bool:
    async with _session() as db:
        cur = await db.execute(
            "INSERT OR IGNORE INTO banners (vk_id, code) VALUES (?, ?)",
            (vk_id, code),
        )
        await db.commit()
        return cur.rowcount > 0


async def get_banners(vk_id: int) -> set:
    async with _session() as db:
        cur = await db.execute(
            "SELECT code FROM banners WHERE vk_id = ?", (vk_id,)
        )
        return {r[0] for r in await cur.fetchall()}


async def get_arch_kurgan_state() -> Optional[dict]:
    """Получить состояние Архикургана из БД."""
    async with _session() as db:
        cur = await db.execute(
            "SELECT state FROM arch_kurgan_state WHERE id = 1"
        )
        row = await cur.fetchone()
        if row:
            # Поля снятых механик в старой записи читателя не смущают: их
            # отсекает `game.archkurgan.state_from_raw`.
            return json.loads(row[0])
        return None


async def set_arch_kurgan_state(state: dict) -> None:
    """Сохранить состояние Архикургана в БД."""
    async with _session() as db:
        await db.execute(
            "CREATE TABLE IF NOT EXISTS arch_kurgan_state (id INTEGER PRIMARY KEY, state TEXT NOT NULL)"
        )
        await db.execute(
            "INSERT OR REPLACE INTO arch_kurgan_state (id, state) VALUES (1, ?)",
            (json.dumps(state, ensure_ascii=False, default=list),),
        )
        await db.commit()


async def get_tops_snapshot() -> Optional[dict]:
    """Снапшот списков: время обновления, города и братчины (JSON, одна строка).

    Города и братчины считаются одним проходом по игрокам, поэтому и лежат
    вместе. Старый формат (просто список городов) читается так же — иначе
    первый же запрос после обновления падал бы.
    """
    async with _session() as db:
        cur = await db.execute(
            "SELECT updated_at, data FROM top_snapshot WHERE id = 1"
        )
        row = await cur.fetchone()
        if not row:
            return None
        data = json.loads(row[1])
        if isinstance(data, list):
            # Старый формат (одни города): срок обнуляем, чтобы первый же
            # заход дописал братчины в новый вид снапшота.
            return {"updated_at": 0, "players": data, "clans": []}
        return {"updated_at": int(row[0]),
                "players": data.get("players", []),
                "clans": data.get("clans", [])}


async def set_tops_snapshot(updated_at: int, players: list, clans: list) -> None:
    """Сохранить снапшот списков (перезаписывается раз в сутки)."""
    async with _session() as db:
        await db.execute(
            "CREATE TABLE IF NOT EXISTS top_snapshot (id INTEGER PRIMARY KEY, updated_at INTEGER NOT NULL, data TEXT NOT NULL)"
        )
        await db.execute(
            "INSERT OR REPLACE INTO top_snapshot (id, updated_at, data) VALUES (1, ?, ?)",
            (int(updated_at),
             json.dumps({"players": players, "clans": clans}, ensure_ascii=False)),
        )
        await db.commit()


async def all_clans() -> list:
    """Все братчины: [{id, name, leader_vk_id, members}] — для списков."""
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT c.id, c.name, c.leader_vk_id, COUNT(m.vk_id) AS members"
            " FROM clans c LEFT JOIN clan_members m ON m.clan_id = c.id"
            " GROUP BY c.id ORDER BY c.id"
        )
        return [dict(r) for r in await cur.fetchall()]


async def top_warlords(limit: int = 15) -> list:
    """Воеводы: кто больше всех побил соседей (wins). Пустое не показываем."""
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT name, city_name, wins FROM players"
            " WHERE COALESCE(wins, 0) > 0 ORDER BY wins DESC, silver_earned DESC LIMIT ?",
            (int(limit),),
        )
        return [dict(r) for r in await cur.fetchall()]


async def first_deeds() -> list:
    """Подвиги мира: по каждому достижению — кто взял его первым.

    В SQLite голая колонка рядом с MIN() возвращает строку самого min —
    так «первый» и его время берутся одним запросом.
    """
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT a.code, a.vk_id, MIN(a.earned_at) AS earned_at,"
            " p.name, p.city_name FROM achievements a"
            " LEFT JOIN players p ON p.vk_id = a.vk_id"
            " GROUP BY a.code ORDER BY a.earned_at"
        )
        return [dict(r) for r in await cur.fetchall()]


async def add_garrison(owner_vk_id: int, x: int, y: int, army: dict) -> int:
    """Создаёт гарнизон; возвращает его id (для привязки витязя)."""
    async with _session() as db:
        cur = await db.execute(
            "INSERT INTO garrisons (owner_vk_id, x, y, army_json) VALUES (?, ?, ?, ?)",
            (owner_vk_id, x, y, json.dumps(army)),
        )
        await db.commit()
        return cur.lastrowid


async def get_garrisons_at(x: int, y: int) -> list:
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT * FROM garrisons WHERE x = ? AND y = ?", (x, y)
        )
        return [
            {**dict(r), "army": json.loads(r["army_json"])}
            for r in await cur.fetchall()
        ]


async def get_own_garrisons(vk_id: int) -> list:
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT * FROM garrisons WHERE owner_vk_id = ?", (vk_id,)
        )
        return [
            {**dict(r), "army": json.loads(r["army_json"])}
            for r in await cur.fetchall()
        ]


async def get_all_garrisons() -> list:
    """Все гарнизоны сразу: [{owner_vk_id, x, y, army: {slot: count}}]."""
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT owner_vk_id, x, y, army_json FROM garrisons")
        return [
            {
                "owner_vk_id": int(r["owner_vk_id"]),
                "x": r["x"],
                "y": r["y"],
                "army": json.loads(r["army_json"]),
            }
            for r in await cur.fetchall()
        ]


async def delete_garrison(garrison_id: int) -> None:
    async with _session() as db:
        await db.execute("DELETE FROM garrisons WHERE id = ?", (garrison_id,))
        # Витязи, охранявшие удалённый гарнизон, освобождаются (их исход
        # боя решает вызывающий код — ранение при поражении).
        await db.execute(
            "UPDATE heroes SET state = 'home', busy_ref = NULL WHERE busy_ref = ?",
            ("garrison:{}".format(garrison_id),),
        )
        await db.commit()


async def return_garrisons_home(vk_id: int) -> int:
    """Возвращает все гарнизоны игрока домой ОДНОЙ транзакцией.

    Гарнизон забирается заявкой (`DELETE … RETURNING`): рать начисляется
    только по забранной строке, поэтому ни краш, ни второе нажатие
    «Вернуть гарнизон», ни два бота не вернут её дважды.
    Витязи, уехавшие с гарнизонами, освобождаются вместе с ратью.
    """
    total = 0
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "DELETE FROM garrisons WHERE owner_vk_id = ? RETURNING id, army_json", (vk_id,))
        for g in await cur.fetchall():
            army = json.loads(g["army_json"])
            for slot, count in army.items():
                if count:
                    await db.execute(
                        "INSERT INTO armies (vk_id, slot, count) VALUES (?, ?, ?) "
                        "ON CONFLICT(vk_id, slot) DO UPDATE SET count = count + excluded.count",
                        (vk_id, slot, count),
                    )
                total += count
            await db.execute(
                "UPDATE heroes SET state = 'home', busy_ref = NULL WHERE busy_ref = ?",
                ("garrison:{}".format(g["id"]),),
            )
        await db.commit()
    return total


async def return_garrison_at(vk_id: int, x: int, y: int) -> int:
    """Возвращает домой гарнизон игрока только в конкретной точке (x, y).

    Кнопка «🏠 Вернуть гарнизон X Y» в карточке владения: раньше она звала
    return_garrisons_home и отзывала войско из ВСЕХ владений разом.
    Витязи, уехавшие с этим гарнизоном, освобождаются вместе с ратью.
    """
    total = 0
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        # Гарнизон берётся заявкой: второе нажатие кнопки не вернёт ту же рать.
        cur = await db.execute(
            "DELETE FROM garrisons WHERE owner_vk_id = ? AND x = ? AND y = ?"
            " RETURNING id, army_json",
            (vk_id, x, y),
        )
        for g in await cur.fetchall():
            army = json.loads(g["army_json"])
            for slot, count in army.items():
                if count:
                    await db.execute(
                        "INSERT INTO armies (vk_id, slot, count) VALUES (?, ?, ?) "
                        "ON CONFLICT(vk_id, slot) DO UPDATE SET count = count + excluded.count",
                        (vk_id, slot, count),
                    )
                total += count
            await db.execute(
                "UPDATE heroes SET state = 'home', busy_ref = NULL WHERE busy_ref = ?",
                ("garrison:{}".format(g["id"]),),
            )
        await db.commit()
    return total


async def update_garrison_army(garrison_id: int, army: dict) -> None:
    """Перезаписывает состав гарнизона (после потерь в бою)."""
    async with _session() as db:
        await db.execute(
            "UPDATE garrisons SET army_json = ? WHERE id = ?",
            (json.dumps(army), garrison_id),
        )
        await db.commit()


async def expire_estates(now: int) -> list:
    """Удаляет истёкшие владения и возвращает гарнизоны их владельцам.

    Войско возвращается в ТОЙ ЖЕ транзакции, что и удаление владения:
    краш между удалением и возвратом больше не теряет гарнизон.
    """
    expired = []
    async with _session() as conn:
        conn.row_factory = aiosqlite.Row
        # Владение берётся заявкой (`DELETE … RETURNING`): второй проход
        # задачника не вернёт тот же гарнизон вторым рейсом.
        # Соляной промысел у владельца не истекает: даже старая запись со
        # сроком не должна пропасть у игрока.
        cur = await conn.execute(
            "DELETE FROM estates WHERE expires_at IS NOT NULL AND expires_at <= ?"
            " AND NOT (vk_id != 0 AND type IN ('varnitsa', 'solyanaya_varnitsa'))"
            " RETURNING id, x, y, type", (now,))
        rows = await cur.fetchall()
        for row in rows:
            gcur = await conn.execute("SELECT * FROM garrisons WHERE x = ? AND y = ?", (row["x"], row["y"]))
            garrisons = await gcur.fetchall()
            for g in garrisons:
                army = json.loads(g["army_json"])
                expired.append({"vk_id": g["owner_vk_id"], "army": army,
                                "x": row["x"], "y": row["y"],
                                "type": row["type"]})
                for slot, count in army.items():
                    if count:
                        await conn.execute(
                            "INSERT INTO armies (vk_id, slot, count) VALUES (?, ?, ?) "
                            "ON CONFLICT(vk_id, slot) DO UPDATE SET count = count + excluded.count",
                            (g["owner_vk_id"], slot, count),
                        )
                await conn.execute("DELETE FROM garrisons WHERE id = ?", (g["id"],))
                # Витязи истёкшего гарнизона освобождаются вместе с ратью.
                await conn.execute(
                    "UPDATE heroes SET state = 'home', busy_ref = NULL WHERE busy_ref = ?",
                    ("garrison:{}".format(g["id"]),),
                )
        await conn.commit()
    return expired


async def start_spy_mission(vk_id: int, x: int, y: int, ready_at: int) -> None:
    async with _session() as db:
        await db.execute(
            "INSERT INTO spies (vk_id, x, y, ready_at) VALUES (?, ?, ?, ?)"
            " ON CONFLICT(vk_id) DO UPDATE SET x = ?, y = ?, ready_at = ?",
            (vk_id, x, y, ready_at, x, y, ready_at),
        )
        await db.commit()


async def get_spy_mission(vk_id: int):
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM spies WHERE vk_id = ?", (vk_id,))
        row = await cur.fetchone()
        return dict(row) if row else None


async def finish_spy_missions_due(now: int) -> list:
    """Созревшие лазутчики — каждый ровно одному вызову (`DELETE … RETURNING`)."""
    out = []
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "DELETE FROM spies WHERE ready_at <= ? RETURNING vk_id, x, y", (now,))
        for r in await cur.fetchall():
            out.append((r["vk_id"], r["x"], r["y"]))
        await db.commit()
    return out


async def create_rally(clan_id: int, initiator_vk_id: int, x: int, y: int,
                       arrive_at: int, army: dict | None = None) -> None:
    # army — вклад того, кто объявил сбор. В новом порядке рати идут к точке
    # маршем и вклад появляется по прибытии (handle_rally_arrival), поэтому
    # сбор создаётся пустым. Старый параметр остался для тестов и прямых вызовов.
    contribs = [{"vk": initiator_vk_id, "army": dict(army)}] if army else []
    async with _session() as db:
        await db.execute(
            "INSERT INTO rallies (clan_id, x, y, initiator_vk_id, arrive_at, contributions_json)"
            " VALUES (?, ?, ?, ?, ?, ?)"
            " ON CONFLICT(clan_id) DO UPDATE SET"
            " x = ?, y = ?, initiator_vk_id = ?, arrive_at = ?, contributions_json = ?",
            (clan_id, x, y, initiator_vk_id, arrive_at, json.dumps(contribs),
             x, y, initiator_vk_id, arrive_at, json.dumps(contribs)),
        )
        await db.commit()


async def join_rally(clan_id: int, vk_id: int, army: dict) -> bool:
    """Вклад рати в ратный сбор — ровно один на игрока.

    Список вкладов — JSON в строке сбора, а его читают и пишут два пути
    (`join_rally` от прибывшей рати и объявление сбора), поэтому запись идёт
    под замком (`BEGIN IMMEDIATE`): два вклада разом не легли бы в список
    двумя записями, и сбор не получил бы одну и ту же рать дважды.
    """
    async with _session(isolation_level=None) as db:
        await db.execute("BEGIN IMMEDIATE")
        try:
            cur = await db.execute(
                "SELECT contributions_json FROM rallies WHERE clan_id = ?", (clan_id,))
            row = await cur.fetchone()
            if row is None:
                await db.execute("ROLLBACK")
                return False
            contribs = json.loads(row[0])
            for c in contribs:
                if c["vk"] == vk_id:
                    await db.execute("ROLLBACK")
                    return False
            contribs.append({"vk": vk_id, "army": army})
            await db.execute(
                "UPDATE rallies SET contributions_json = ? WHERE clan_id = ?",
                (json.dumps(contribs), clan_id),
            )
            await db.execute("COMMIT")
        except Exception:
            await db.execute("ROLLBACK")
            raise
    return True


async def get_rally(clan_id: int):
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM rallies WHERE clan_id = ?", (clan_id,))
        row = await cur.fetchone()
        if row is None:
            return None
        row = dict(row)
        row["initiator"] = row["initiator_vk_id"]
        row["contributions"] = json.loads(row.pop("contributions_json"))
        return row


async def get_rally_marches(clan_id: int, target_kind: str = "rally") -> list:
    """Рать, что ещё идёт к точке сбора: [{id, vk_id, x, y, army, ready_at}].

    Сбор ссылается на свои марши через target_kind, target_id=clan_id, поэтому
    чужие походы сюда не попадают. target_kind различает ратный сбор на город
    ('rally'), сбор против Архикургана ('arch_rally') и сбор в крепости
    ('campaign'): у братчины может идти только один, а рати одного сбора не
    должны считаться в другом.

    Вид марша здесь не спрашивается намеренно: у сбора бывает два плеча — рати
    идут к точке ('rally'/'campaign'), а дружина общего похода выходит из
    крепости к цели ('campaign_out'). Оба плеча — его, и оба он должен видеть.
    """
    out = []
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT id, vk_id, x, y, army_json, ready_at FROM marches"
            " WHERE target_kind = ? AND target_id = ? ORDER BY ready_at",
            (target_kind, int(clan_id)),
        )
        for r in await cur.fetchall():
            out.append({"id": r["id"], "vk_id": r["vk_id"],
                        "x": r["x"], "y": r["y"],
                        "army": json.loads(r["army_json"]), "ready_at": r["ready_at"]})
    return out


# Таблицы сборов: имя таблицы в SQL подставляется только из этого словаря,
# а не из внешних данных.
_RALLY_TABLES = {"rally": "rallies", "arch_rally": "arch_rallies",
                 "campaign": "clan_campaigns"}


async def get_army_in_gathers(vk_id: int) -> dict:
    """Войско игрока в сборах: вклад в ратный, Архикурган и общий поход.

    Рать, дошедшая до точки сбора, живёт только вкладом в записи сбора, а из
    города уже списана: без этого счёта её не видит ни экран «Армия», ни
    жалование вне города. Таблицы — из `_RALLY_TABLES`: счёт один на все три
    сбора.
    """
    total = {}
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        for table in _RALLY_TABLES.values():
            cur = await db.execute(
                "SELECT contributions_json FROM {}".format(table))
            for r in await cur.fetchall():
                for c in json.loads(r["contributions_json"] or "[]"):
                    if int(c.get("vk") or 0) != int(vk_id):
                        continue
                    for slot, count in (c.get("army") or {}).items():
                        total[slot] = total.get(slot, 0) + int(count or 0)
    return {s: c for s, c in total.items() if c}


async def _bump_arrive_at(table: str, clan_id: int, when: int, only_extend: bool) -> int | None:
    """Двигает срок выступления сбора в таблице table.

    only_extend — только вперёд (ждём опоздавших). Возвращает новый срок или
    None, если сбора уже нет.
    """
    name = _RALLY_TABLES[table]
    async with _session() as db:
        if only_extend:
            await db.execute(
                "UPDATE {} SET arrive_at = MAX(arrive_at, ?) WHERE clan_id = ?".format(name),
                (int(when), int(clan_id)),
            )
        else:
            await db.execute(
                "UPDATE {} SET arrive_at = ? WHERE clan_id = ?".format(name),
                (int(when), int(clan_id)),
            )
        await db.commit()
        cur = await db.execute(
            "SELECT arrive_at FROM {} WHERE clan_id = ?".format(name), (int(clan_id),))
        row = await cur.fetchone()
        return int(row[0]) if row else None


async def set_rally_arrive_at(clan_id: int, when: int, only_extend: bool = False) -> int | None:
    """Срок выступления ратного сбора на город."""
    return await _bump_arrive_at("rally", clan_id, when, only_extend)


async def set_arch_rally_arrive_at(clan_id: int, when: int, only_extend: bool = False) -> int | None:
    """Срок выступления сбора против Архикургана."""
    return await _bump_arrive_at("arch_rally", clan_id, when, only_extend)


async def set_campaign_arrive_at(clan_id: int, when: int, only_extend: bool = False) -> int | None:
    """Срок выступления общего похода братчины."""
    return await _bump_arrive_at("campaign", clan_id, when, only_extend)


async def take_rally_marches(clan_id: int, target_kind: str = "rally") -> list:
    """Снимает марши сбора с очереди и отдаёт их рати (для возврата домой).

    Строка берётся по прочитанному сроку: чужая заявка (`game.claim.take`)
    отодвигает `ready_at`, и рать под боем отмена сбора не тронет — её судьбу
    дорешит бой, а сама она дойдёт до точки и повернёт домой (сбора уже нет).
    Тем же порядком отмена снимается ровно один раз: два отзыва подряд возьмут
    одну и ту же строку не дважды, а единожды.
    """
    out = []
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        now = int(time.time())
        cur = await db.execute(
            "SELECT id, vk_id, army_json, ready_at, held_until FROM marches"
            " WHERE target_kind = ? AND target_id = ?",
            (target_kind, int(clan_id)),
        )
        rows = [dict(r) for r in await cur.fetchall()]
        for r in rows:
            if int(r["held_until"]) > now:
                continue      # рать под чужим боем: её судьбу дорешит он
            cur = await db.execute(
                "DELETE FROM marches WHERE id = ? AND ready_at = ? AND held_until = ?",
                (int(r["id"]), int(r["ready_at"]), int(r["held_until"])),
            )
            if cur.rowcount:
                out.append({"id": r["id"], "vk_id": r["vk_id"],
                            "army": json.loads(r["army_json"])})
        await db.commit()
    return out


async def pop_due_rallies(now: int) -> list:
    """Забирает созревшие ратные сборы атомарно (DELETE…RETURNING)."""
    out = []
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "DELETE FROM rallies WHERE arrive_at <= ? RETURNING *", (now,)
        )
        for r in await cur.fetchall():
            out.append({
                "clan_id": r["clan_id"],
                "x": r["x"],
                "y": r["y"],
                "initiator": r["initiator_vk_id"],
                "contributions": json.loads(r["contributions_json"]),
            })
        await db.commit()
    return out


async def cancel_rally_refund(clan_id: int) -> bool:
    rally = await get_rally(clan_id)
    if rally is None:
        return False
    for c in rally["contributions"]:
        for slot, cnt in c["army"].items():
            await add_army(c["vk"], slot, cnt)
    async with _session() as db:
        await db.execute("DELETE FROM rallies WHERE clan_id = ?", (clan_id,))
        await db.commit()
    return True


async def create_arch_rally(clan_id: int, initiator_vk_id: int, arrive_at: int,
                            army: dict | None = None) -> None:
    # army — вклад того, кто объявил сбор. Рати идут к орде маршем (как и в
    # ратном сборе на город) и входят в дружину по прибытии, поэтому сбор
    # создаётся пустым. Старый параметр остался для тестов и прямых вызовов.
    contribs = [{"vk": initiator_vk_id, "army": dict(army)}] if army else []
    async with _session() as db:
        await db.execute(
            "INSERT INTO arch_rallies (clan_id, initiator_vk_id, arrive_at, contributions_json)"
            " VALUES (?, ?, ?, ?)"
            " ON CONFLICT(clan_id) DO UPDATE SET"
            " initiator_vk_id = ?, arrive_at = ?, contributions_json = ?",
            (clan_id, initiator_vk_id, arrive_at, json.dumps(contribs),
             initiator_vk_id, arrive_at, json.dumps(contribs)),
        )
        await db.commit()


async def join_arch_rally(clan_id: int, vk_id: int, army: dict) -> bool:
    """Вклад рати в сбор на Архикурган — тот же замок, что у ратного сбора."""
    async with _session(isolation_level=None) as db:
        await db.execute("BEGIN IMMEDIATE")
        try:
            cur = await db.execute(
                "SELECT contributions_json FROM arch_rallies WHERE clan_id = ?", (clan_id,))
            row = await cur.fetchone()
            if row is None:
                await db.execute("ROLLBACK")
                return False
            contribs = json.loads(row[0])
            for c in contribs:
                if c["vk"] == vk_id:
                    await db.execute("ROLLBACK")
                    return False
            contribs.append({"vk": vk_id, "army": army})
            await db.execute(
                "UPDATE arch_rallies SET contributions_json = ? WHERE clan_id = ?",
                (json.dumps(contribs), clan_id),
            )
            await db.execute("COMMIT")
        except Exception:
            await db.execute("ROLLBACK")
            raise
    return True


async def get_arch_rally(clan_id: int):
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM arch_rallies WHERE clan_id = ?", (clan_id,))
        row = await cur.fetchone()
        if row is None:
            return None
        row = dict(row)
        row["initiator"] = row["initiator_vk_id"]
        row["contributions"] = json.loads(row.pop("contributions_json"))
        return row


async def cancel_arch_rally_refund(clan_id: int) -> bool:
    rally = await get_arch_rally(clan_id)
    if rally is None:
        return False
    for c in rally["contributions"]:
        for slot, cnt in c["army"].items():
            await add_army(c["vk"], slot, cnt)
    async with _session() as db:
        await db.execute("DELETE FROM arch_rallies WHERE clan_id = ?", (clan_id,))
        await db.commit()
    return True


async def pop_due_arch_rallies(now: int) -> list:
    """Забирает созревшие сборы на Архикурган атомарно (DELETE…RETURNING)."""
    out = []
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "DELETE FROM arch_rallies WHERE arrive_at <= ? RETURNING *", (now,)
        )
        for r in await cur.fetchall():
            out.append({
                "clan_id": r["clan_id"],
                "initiator": r["initiator_vk_id"],
                "contributions": json.loads(r["contributions_json"]),
            })
        await db.commit()
    return out


# —— Общий поход братчины: рати сходятся в крепости, дружина выходит оттуда ——
#
# Запись живёт ровно один этап: пока рати собираются в крепости. Когда дружина
# выходит из крепости, поход снимается с очереди и дело берёт на себя ратный
# сбор у цели (таблица `rallies`) — со всей его боевой частью.

async def create_campaign(clan_id: int, initiator_vk_id: int, target_x: int,
                          target_y: int, arrive_at: int,
                          army: dict | None = None) -> None:
    # army — вклад того, кто объявил поход (старый параметр для тестов): рати
    # идут к крепости маршем и входят в дружину по прибытии.
    contribs = [{"vk": initiator_vk_id, "army": dict(army)}] if army else []
    async with _session() as db:
        await db.execute(
            "INSERT INTO clan_campaigns"
            " (clan_id, target_x, target_y, initiator_vk_id, arrive_at, contributions_json)"
            " VALUES (?, ?, ?, ?, ?, ?)"
            " ON CONFLICT(clan_id) DO UPDATE SET"
            " target_x = ?, target_y = ?, initiator_vk_id = ?, arrive_at = ?,"
            " contributions_json = ?",
            (clan_id, int(target_x), int(target_y), initiator_vk_id, int(arrive_at),
             json.dumps(contribs),
             int(target_x), int(target_y), initiator_vk_id, int(arrive_at),
             json.dumps(contribs)),
        )
        await db.commit()


async def get_campaign(clan_id: int):
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM clan_campaigns WHERE clan_id = ?", (clan_id,))
        row = await cur.fetchone()
        if row is None:
            return None
        row = dict(row)
        row["initiator"] = row["initiator_vk_id"]
        row["x"] = row["target_x"]
        row["y"] = row["target_y"]
        row["contributions"] = json.loads(row.pop("contributions_json"))
        return row


async def join_campaign(clan_id: int, vk_id: int, army: dict) -> bool:
    """Вклад рати в общий поход — ровно один на игрока, тем же замком."""
    async with _session(isolation_level=None) as db:
        await db.execute("BEGIN IMMEDIATE")
        try:
            cur = await db.execute(
                "SELECT contributions_json FROM clan_campaigns WHERE clan_id = ?", (clan_id,))
            row = await cur.fetchone()
            if row is None:
                await db.execute("ROLLBACK")
                return False
            contribs = json.loads(row[0])
            for c in contribs:
                if c["vk"] == vk_id:
                    await db.execute("ROLLBACK")
                    return False
            contribs.append({"vk": vk_id, "army": army})
            await db.execute(
                "UPDATE clan_campaigns SET contributions_json = ? WHERE clan_id = ?",
                (json.dumps(contribs), clan_id),
            )
            await db.execute("COMMIT")
        except Exception:
            await db.execute("ROLLBACK")
            raise
    return True


async def pop_due_campaigns(now: int) -> list:
    """Забирает созревшие походы атомарно (DELETE…RETURNING)."""
    out = []
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "DELETE FROM clan_campaigns WHERE arrive_at <= ? RETURNING *", (int(now),)
        )
        for r in await cur.fetchall():
            out.append({
                "clan_id": r["clan_id"],
                "x": r["target_x"],
                "y": r["target_y"],
                "initiator": r["initiator_vk_id"],
                "contributions": json.loads(r["contributions_json"]),
            })
        await db.commit()
    return out


async def cancel_campaign_refund(clan_id: int) -> bool:
    """Отмена похода: вклады возвращаются их владельцам дома."""
    campaign = await get_campaign(clan_id)
    if campaign is None:
        return False
    for c in campaign["contributions"]:
        for slot, cnt in c["army"].items():
            if cnt:
                await add_army(c["vk"], slot, cnt)
    async with _session() as db:
        await db.execute("DELETE FROM clan_campaigns WHERE clan_id = ?", (clan_id,))
        await db.commit()
    return True


async def start_patrol(vk_id: int, x: int, y: int, ready_at: int) -> None:
    async with _session() as db:
        await db.execute(
            "INSERT INTO patrols (vk_id, x, y, ready_at) VALUES (?, ?, ?, ?)"
            " ON CONFLICT(vk_id) DO UPDATE SET x = ?, y = ?, ready_at = ?",
            (vk_id, x, y, ready_at, x, y, ready_at),
        )
        await db.commit()


async def get_patrol(vk_id: int):
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM patrols WHERE vk_id = ?", (vk_id,))
        row = await cur.fetchone()
        return dict(row) if row else None


async def finish_patrols_due(now: int) -> list:
    """Созревшие патрули, каждый ровно одному вызову (`DELETE … RETURNING`).

    Дозорный проход один, но патруль — тот же класс, что найм и стройка:
    без заявки второй проход выдал бы награду за один и тот же обход дважды.
    """
    out = []
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "DELETE FROM patrols WHERE ready_at <= ? RETURNING vk_id, x, y", (now,))
        for r in await cur.fetchall():
            # Патруль — это тоже разведка: засчитываем её в поручение
            # «Проведи первую разведку» (как и полноценные разведки).
            await db.execute(
                "UPDATE players SET scouts_done = scouts_done + 1 WHERE vk_id = ?",
                (r["vk_id"],),
            )
            out.append((r["vk_id"], r["x"], r["y"]))
        await db.commit()
    return out


async def add_discovery(vk_id: int, x: int, y: int, tier: int) -> None:
    async with _session() as db:
        await db.execute(
            "INSERT INTO discoveries (vk_id, x, y, tier) VALUES (?, ?, ?, ?)",
            (vk_id, x, y, tier),
        )
        await db.commit()


async def get_discoveries(vk_id: int) -> list:
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT * FROM discoveries WHERE vk_id = ? ORDER BY id", (vk_id,)
        )
        return [dict(r) for r in await cur.fetchall()]


async def get_all_kurgan_cells() -> set:
    """{(x, y)} все курганы всех игроков — общий пулл.

    Два игрока могут найти один и тот же курган: кто пришёл первым, того и
    добыча. Нужно при генерации новых находок, чтобы не дублировать клетку.
    """
    async with _session() as db:
        cur = await db.execute("SELECT x, y FROM discoveries")
        return {(int(r[0]), int(r[1])) for r in await cur.fetchall()}


async def delete_discovery(discovery_id: int) -> None:
    async with _session() as db:
        await db.execute("DELETE FROM discoveries WHERE id = ?", (discovery_id,))
        await db.commit()


async def delete_discoveries_at(x: int, y: int) -> int:
    """Удаляет находку кургана (x, y) у ВСЕХ игроков. Возвращает число удалённых.

    Курган общий: когда один игрок отправил на него рать, холм должен пропасть
    из списков остальных — дважды одну и ту же насыпь не грабят.
    """
    async with _session() as db:
        cur = await db.execute("DELETE FROM discoveries WHERE x = ? AND y = ?", (x, y))
        await db.commit()
        return cur.rowcount if cur.rowcount and cur.rowcount > 0 else 0


async def trim_discoveries(vk_id: int, max_count: int) -> int:
    """Удаляет самые старые разведанные курганы сверх лимита.
    Возвращает число удалённых."""
    async with _session() as db:
        cur = await db.execute(
            "SELECT id FROM discoveries WHERE vk_id = ? ORDER BY id", (vk_id,))
        ids = [row[0] for row in await cur.fetchall()]
        if len(ids) <= max_count:
            return 0
        stale = ids[:-max_count]
        for did in stale:
            await db.execute("DELETE FROM discoveries WHERE id = ?", (did,))
        await db.commit()
        return len(stale)


async def add_science_points(vk_id: int, delta: float) -> None:
    # Держим полную точность: round(..., 1) обнулял набегающие за короткие
    # тики доли очка, и наука у активных игроков "стояла на месте".
    async with _session() as db:
        await db.execute(
            "UPDATE players SET science_points = science_points + ? WHERE vk_id = ?",
            (delta, vk_id),
        )
        await db.commit()


async def spend_science_points(vk_id: int, amount: int) -> bool:
    async with _session() as db:
        cur = await db.execute(
            "UPDATE players SET science_points = science_points - ?"
            " WHERE vk_id = ? AND science_points >= ?",
            (amount, vk_id, amount),
        )
        await db.commit()
        return cur.rowcount > 0


async def apply_loot(vk_id: int, loot: dict, silver_is_earned: bool = True,
                    kind: str = "loot", note: str = "") -> dict:
    """Добавляет добычу с учётом вместимости амбаров (серебро — без лимита).

    ``silver_is_earned=False`` — для серебра, которое игрок получает обратно,
    а не добывает (выдача из казны братчины): иначе его можно было бы гонять
    по кругу «взнос в казну → выдача» и накручивать славу за добытое серебро.

    **Возвращает то, что в амбары не влезло** (`{ресурс: остаток}`): караван
    по этому остатку возвращает добро отправителю, а не теряет его молча
    (см. `game/sweepers._deliver_caravan`). Серебро умещается всегда и в остаток
    не попадает.
    """
    from game.buildings import city_storage_cap

    player = await get_player(vk_id)
    levels = await get_levels(vk_id)
    # Потолок — тот же, что у тика и на экране (с наукой «Житница»). Пока тут
    # стоял голый `storage_cap`, начисление писалось как `min(запас + приход,
    # 90 000)`: у игрока с 108 000 в амбарах любое событие или караван ОБРЕЗАЛИ
    # запас ВНИЗ до 90 000 — находка «+630 еды» съедала 18 000 еды.
    cap = city_storage_cap(levels, await get_sciences(vk_id))
    sets = []
    params = []
    left = {}
    landed = {}
    for res_name, amount in loot.items():
        if res_name == "silver":
            sets.append("silver = silver + ?")
            params.append(amount)
            landed["silver"] = int(amount)
            if silver_is_earned:
                sets.append("silver_earned = silver_earned + ?")
                params.append(amount)
        else:
            before = player[res_name] or 0
            if before + amount > cap:
                left[res_name] = round(before + amount - cap, 3)
            landed[res_name] = int(amount) - int(max(0, round(before + amount - cap, 3)))
            sets.append(f"{res_name} = min({res_name} + ?, ?)")
            params.extend([amount, cap])
    if not sets:
        return {}
    async with _session() as db:
        await db.execute(
            f"UPDATE players SET {', '.join(sets)} WHERE vk_id = ?",
            [*params, vk_id],
        )
        await db.commit()
    # В журнал идёт только то, что ЛЕГЛО в амбары: если часть не влезла и
    # уехала назад, обещать игроку полную добычу в следе нельзя.
    await log_res(vk_id, kind, landed, note)
    return left


async def apply_robbery_loot(vk_id: int, loot: dict, kind: str = "loot",
                             note: str = "") -> tuple:
    """Начисляет добычу игроку: 10% уходит в казну его братчины.

    Возвращает пару: что ушло в казну и что не влезло в амбары (пустые
    словари, если братчины нет / всё влезло). Налог снимается только с
    грабежа — рефанды, квесты и караваны идут через apply_loot без десятины.
    Остаток нужен вести: иначе игрок читает «сдал на склад» про добро,
    которого на складе нет, и ищет его в журнале.
    """
    if not loot:
        return {}, {}
    clan = await get_member_clan(vk_id)
    if not clan:
        return {}, await apply_loot(vk_id, loot, kind=kind, note=note)
    tithe = {}
    remainder = {}
    for r, v in loot.items():
        if r not in ("gold", "wood", "grain", "stone", "iron", "silver"):
            remainder[r] = v
            continue
        t = int(v) // 10
        tithe[r] = t if t > 0 else 0
        remainder[r] = v - tithe[r]
    taken = {}
    if any(tithe.values()):
        tithe = {r: v for r, v in tithe.items() if v > 0}
        taken = await clan_receive(clan["id"], tithe)
        for r, v in taken.items():
            await log_treasury(clan["id"], "tithe", vk_id, None, r, v)
        # Кладовая полна — десятина остаётся добытчику: она уже вычтена из
        # добычи, и пропадать ей негде.
        for r, v in tithe.items():
            left = v - int(taken.get(r, 0))
            if left > 0:
                remainder[r] = remainder.get(r, 0) + left
        # В журнале игрока десятина — отдельная пропажа со своим именем:
        # иначе из добычи «пропадало» бы то, что ушло в общий сундук.
        if taken:
            await log_res(vk_id, "tithe",
                          {r: -int(v) for r, v in taken.items()},
                          "в казну братчины «{}»".format(clan["name"]))
    left = await apply_loot(vk_id, remainder, kind=kind, note=note)
    return taken, left


async def add_gold(vk_id: int, amount: int, kind: str = "loot",
                   note: str = "") -> None:
    """Начисляет золото напрямую, без учёта вместимости амбаров."""
    if not amount:
        return
    async with _session() as db:
        await db.execute(
            "UPDATE players SET gold = gold + ? WHERE vk_id = ?", (amount, vk_id)
        )
        await db.commit()
    await log_res(vk_id, kind, {"gold": int(amount)}, note)


async def deduct_resources(vk_id: int, costs: dict, kind: str = "raid",
                           note: str = "") -> None:
    """Списывает ресурсы без проверки остатка (урон по городу): минус в журнал."""
    if not costs:
        return
    sets = ", ".join(f"{res} = max({res} - ?, 0)" for res in costs)
    async with _session() as db:
        await db.execute(
            f"UPDATE players SET {sets} WHERE vk_id = ?",
            [*costs.values(), vk_id],
        )
        await db.commit()
    await log_res(vk_id, kind, {r: -int(v) for r, v in costs.items()}, note)
