# -*- coding: utf-8 -*-
"""
Сборы (rally), архикурган и кампании.

Вынесено из db_queries.py; db.py остаётся фасадом.
"""
import json
import time
import aiosqlite


from db_core import _session  # noqa: F401 — соединения живут в ядре

from db_army import add_army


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
