# -*- coding: utf-8 -*-
"""
Гарнизоны у владений и шпионские задания.

Вынесено из db_queries.py; db.py остаётся фасадом.
"""
import json
import aiosqlite


from db_core import _session  # noqa: F401 — соединения живут в ядре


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


async def return_garrison_half(vk_id: int, x: int, y: int) -> dict:
    """Забирает домой половину гарнизона в точке, остальное остаётся служить.

    Половина — по каждому роду отдельно, с округлением вниз: род из одного
    воина остаётся целиком. Строка гарнизона читается и переписывается под
    замком (`BEGIN IMMEDIATE`), поэтому второе нажатие не вернёт ту же рать
    дважды. Витязи остаются с оставшейся половиной; если не осталось никого,
    гарнизон удаляется вместе с привязкой витязей.
    """
    taken: dict = {}
    async with _session(isolation_level=None) as db:
        await db.execute("BEGIN IMMEDIATE")
        try:
            db.row_factory = aiosqlite.Row
            cur = await db.execute(
                "SELECT id, army_json FROM garrisons"
                " WHERE owner_vk_id = ? AND x = ? AND y = ?",
                (vk_id, x, y),
            )
            for g in await cur.fetchall():
                army = json.loads(g["army_json"])
                part, rest = {}, {}
                for slot, count in army.items():
                    count = int(count or 0)
                    take = count // 2
                    if take > 0:
                        part[slot] = take
                    if count - take > 0:
                        rest[slot] = count - take
                if not part:
                    continue
                for slot, count in part.items():
                    await db.execute(
                        "INSERT INTO armies (vk_id, slot, count) VALUES (?, ?, ?) "
                        "ON CONFLICT(vk_id, slot) DO UPDATE SET count = count + excluded.count",
                        (vk_id, slot, count),
                    )
                    taken[slot] = taken.get(slot, 0) + count
                if rest:
                    await db.execute(
                        "UPDATE garrisons SET army_json = ? WHERE id = ?",
                        (json.dumps(rest), g["id"]),
                    )
                else:
                    await db.execute("DELETE FROM garrisons WHERE id = ?", (g["id"],))
                    await db.execute(
                        "UPDATE heroes SET state = 'home', busy_ref = NULL WHERE busy_ref = ?",
                        ("garrison:{}".format(g["id"]),),
                    )
            await db.execute("COMMIT")
        except Exception:
            await db.execute("ROLLBACK")
            raise
    return taken


async def update_garrison_army(garrison_id: int, army: dict) -> None:
    """Перезаписывает состав гарнизона (после потерь в бою)."""
    async with _session() as db:
        await db.execute(
            "UPDATE garrisons SET army_json = ? WHERE id = ?",
            (json.dumps(army), garrison_id),
        )
        await db.commit()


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
