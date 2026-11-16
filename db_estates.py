# -*- coding: utf-8 -*-
"""
Владения: поместья, захват, сроки и дикие имения.

Вынесено из db_queries.py; db.py остаётся фасадом.
"""
import json
import random
import time
import aiosqlite


from db_core import _session  # noqa: F401 — соединения живут в ядре

from db_notifications import add_notification
from game.units import ru_name


async def save_intel_note(vk_id: int, x: int, y: int, owner_vk: int,
                          owner_line: str) -> None:
    """Запомнить, кого дозор увидел хозяином клетки.

    Запись одна на смотрящего и клетку: новый доклад затирает старый. Имя
    хранится готовым (`owner_line`) — это то, что принесли птицы, и чужая
    смена имени задним числом доклад не переписывает.
    """
    async with _session() as db:
        await db.execute(
            "INSERT INTO intel_notes (vk_id, x, y, owner_vk, owner_line, seen_at)"
            " VALUES (?, ?, ?, ?, ?, ?)"
            " ON CONFLICT (vk_id, x, y) DO UPDATE SET"
            " owner_vk = excluded.owner_vk, owner_line = excluded.owner_line,"
            " seen_at = excluded.seen_at",
            (int(vk_id), int(x), int(y), int(owner_vk or 0), owner_line or "",
             int(time.time())))
        await db.commit()


async def get_intel_note(vk_id: int, x: int, y: int) -> dict | None:
    """Последний доклад дозора об этой клетке — или None, если не смотрели."""
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT * FROM intel_notes WHERE vk_id = ? AND x = ? AND y = ?",
            (int(vk_id), int(x), int(y)))
        row = await cur.fetchone()
        return dict(row) if row else None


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
            + ", ".join("{} ×{}".format(ru_name(s), n) for s, n in army.items()),
        )
    return len(remove)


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
