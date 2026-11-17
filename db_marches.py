# -*- coding: utf-8 -*-
"""
Походы и обозы: marches, transfers, разведанные клетки.

Вынесено из db_queries.py; db.py остаётся фасадом.
"""
import json
import time
import aiosqlite


from db_core import _session  # noqa: F401 — соединения живут в ядре

from db_rallies import get_army_in_gathers
from db_expeditions import get_expeditions
from db_garrisons import get_own_garrisons


async def start_march(vk_id: int, x: int, y: int, army: dict, ready_at: int,
                      kind: str = "attack", target_kind: str = "",
                      target_id: int = 0, plan: str = "") -> dict:
    """Рать в путь. plan — замысел боя (game/plans.py): он ждёт рать у цели."""
    async with _session() as db:
        cur = await db.execute(
            "INSERT INTO marches (vk_id, x, y, army_json, ready_at, kind, created_at,"
            " target_kind, target_id, plan)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (vk_id, x, y, json.dumps(army), ready_at, kind, int(time.time()),
             target_kind, target_id, plan or ""),
        )
        await db.commit()
        return {"id": cur.lastrowid, "vk_id": vk_id, "x": x, "y": y,
                "army": dict(army), "ready_at": ready_at, "kind": kind,
                "target_kind": target_kind, "target_id": target_id,
                "plan": plan or ""}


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
                        " DELETE FROM marches WHERE ready_at <= ? AND held_until <= ?"
            " RETURNING id, vk_id, x, y, army_json, kind, created_at, target_kind,"
            " target_id, loot_json, plan",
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
                # Замысел боя: из старой базы его может не быть — бой тогда
                # идёт как раньше, без замысла.
                "plan": r["plan"] if "plan" in r.keys() else "",
                "loot": json.loads(loot_raw or "{}"),
            })
        await db.commit()
    return out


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
                "plan": r["plan"] if "plan" in r.keys() else "",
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
        # Груз обратного марша: перехватчику есть что взять с обоза.
        d["loot"] = json.loads(d.get("loot_json") or "{}")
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
