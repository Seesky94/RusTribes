# -*- coding: utf-8 -*-
"""
Мир: рейды, лагеря, события на карте, координаты, разведка.

Вынесено из db_queries.py; db.py остаётся фасадом.
"""
import json
import random
import time
import aiosqlite


from db_core import _session  # noqa: F401 — соединения живут в ядре

from db_common import get_player
from db_army import get_army
from db_estates import remove_random_estate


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
    Клетки AI-городов тоже заняты: город игрока поверх них не встанет.
    """
    cells = {tuple(v) for v in (await get_all_city_coords()).values()}
    for city in await get_all_ai_cities():
        cells.add((city["map_x"], city["map_y"]))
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

async def get_all_ai_cities() -> list:
    """Все AI-города мира. В этих городах нет человека: это фон мировой
    карты (своя таблица, поэтому им не шлются уведомления и не читаются
    чужие механики вроде захвата)."""
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT * FROM ai_cities ORDER BY id")
        return [dict(r) for r in await cur.fetchall()]


async def create_ai_city(name: str, nation: str, x: int, y: int, now: int) -> int:
    """Посадить новый AI-город в пустую клетку."""
    async with _session() as db:
        cur = await db.execute(
            "INSERT INTO ai_cities (name, nation, map_x, map_y, level,"
            " gold, wood, grain, stone, iron, income_at)"
            " VALUES (?, ?, ?, ?, 1, 300, 300, 300, 300, 300, ?)",
            (name, nation, int(x), int(y), int(now)))
        await db.commit()
        return cur.lastrowid


async def bump_ai_city(city_id: int, level: int, amounts: dict, now: int) -> None:
    """Движение AI-города после прохода свипера: уровень и добро."""
    async with _session() as db:
        await db.execute(
            "UPDATE ai_cities SET level = ?, gold = ?, wood = ?, grain = ?,"
            " stone = ?, iron = ?, income_at = ? WHERE id = ?",
            (int(level), int(amounts.get("gold", 0)), int(amounts.get("wood", 0)),
             int(amounts.get("grain", 0)), int(amounts.get("stone", 0)),
             int(amounts.get("iron", 0)), int(now), int(city_id)))
        await db.commit()
