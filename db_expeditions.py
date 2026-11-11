# -*- coding: utf-8 -*-
"""
Экспедиции и артефакты.

Вынесено из db_queries.py; db.py остаётся фасадом.
"""
import json
import aiosqlite


from db_core import _session  # noqa: F401 — соединения живут в ядре

from db_common import get_player
from db_clans import apply_robbery_loot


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
