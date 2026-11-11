# -*- coding: utf-8 -*-
"""
Патрули и открытия на карте (курганы).

Вынесено из db_queries.py; db.py остаётся фасадом.
"""
import aiosqlite


from db_core import _session  # noqa: F401 — соединения живут в ядре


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
