# -*- coding: utf-8 -*-
"""Дозор: что игрок видит на трактах.

Гильдия разведчиков держит постоянный обзор вокруг города (радиус от
уровня здания), а патрули и птицы навсегда наносят на карту разведанные
локации 10×10. Караваны и рати игроков, оказавшиеся в зоне обзора,
попадают в «Походы» — с позицией, остатком пути и временем, спустя
которое цель уйдёт из досягаемости и пропадёт из списка.
"""

import time

import db
from game.buildings import patrol_radius

RES_TITLES_RU = {"gold": "золото", "wood": "дерево", "grain": "еда",
                 "stone": "камень", "iron": "железо", "silver": "серебро"}

# Кто показывается в «Походах»: любые войска игроков, кроме своих.
# Отряды к курганам живут своей таблицей (`expeditions`) и добавляются
# отдельно — в поле это такие же рати: их видно и можно перехватить.
VISIBLE_KINDS = {"attack", "rob", "slaves", "reinforce",
                 "intercept", "estate_capture", "estate_garrison",
                 "camp_destroy", "return",
                 # Рать, идущая к точке ратного сбора: её тоже видно в «Походах»
                 # и можно перехватить, как любую чужую рать в поле.
                 "rally",
                 # Одиночный штурм Архикургана — тоже настоящий поход.
                 "arch_attack",
                 # Вылазки к событиям на карте — такие же рати в поле.
                 "site_raid", "site_clear", "site_science",
                 "site_gold", "site_mine"}


def position_of(item: dict, now: int) -> tuple:
    """Клетка цели в момент now: линейная интерполяция по пути.

    item — караван или марш с полями from_x, from_y (старт), x, y (цель),
    created_at, ready_at, kind. «Покупка с рынка» едет туда и обратно,
    возвращающаяся рать (kind=return) — из (x,y) домой.
    """
    total = (item.get("ready_at") or 0) - (item.get("created_at") or 0)
    if total <= 0:
        return item.get("x", 0), item.get("y", 0)
    p = max(0.0, min(1.0, (now - (item.get("created_at") or 0)) / total))
    if item.get("kind") == "market":
        # Первая половина пути — к продавцу, вторая — обратно с товаром.
        fx, fy, tx, ty = item["from_x"], item["from_y"], item["x"], item["y"]
        if p < 0.5:
            k = p * 2
            return round(fx + (tx - fx) * k), round(fy + (ty - fy) * k)
        k = (p - 0.5) * 2
        return round(tx + (fx - tx) * k), round(ty + (fy - ty) * k)
    if item.get("kind") == "return":
        fx, fy, tx, ty = item["x"], item["y"], item["from_x"], item["from_y"]
    else:
        fx, fy, tx, ty = item["from_x"], item["from_y"], item["x"], item["y"]
    return round(fx + (tx - fx) * p), round(fy + (ty - fy) * p)


def _in_rect(cx: float, cy: float, rect: tuple) -> bool:
    x0, y0, x1, y1 = rect
    return x0 <= cx <= x1 and y0 <= cy <= y1


def _exit_time_in_rect(item: dict, rect: tuple, now: int, seg: tuple) -> float | None:
    """Секунд до выхода из прямоугольника зоны (или None — цель остаётся).

    Путь на сегменте seg=(fx, fy, tx, ty) линеен: x(p)=fx+(tx-fx)*p.
    Находим минимальный p>p_now, при котором координата пересекает границу.
    """
    fx, fy, tx, ty = seg
    total = (item.get("ready_at") or 0) - (item.get("created_at") or 0)
    if total <= 0:
        return None
    p_now = max(0.0, min(1.0, (now - (item.get("created_at") or 0)) / total))
    x0, y0, x1, y1 = rect
    vx, vy = tx - fx, ty - fy
    cands = []
    if vx > 0 and x1 > fx:
        cands.append((x1 - fx) / vx)
    elif vx < 0 and x0 < fx:
        cands.append((x0 - fx) / vx)
    if vy > 0 and y1 > fy:
        cands.append((y1 - fy) / vy)
    elif vy < 0 and y0 < fy:
        cands.append((y0 - fy) / vy)
    if not cands:
        return None
    p_exit = min(c for c in cands if c > p_now + 1e-6)
    return (p_exit - p_now) * total


def time_left_in_zone(item: dict, zones: list, now: int) -> int:
    """Секунд, пока цель останется в досягаемости (минимум по зонам и пути).

    Если цель стоит на месте или не движется к выходу — вернётся время
    до прибытия (после него цели и так не станет).
    """
    left = max(0, (item.get("ready_at") or now) - now)
    total = (item.get("ready_at") or 0) - (item.get("created_at") or 0)
    segments = []
    if item.get("kind") == "market":
        segments.append((item["from_x"], item["from_y"], item["x"], item["y"]))
        segments.append((item["x"], item["y"], item["from_x"], item["from_y"]))
    elif item.get("kind") == "return":
        segments.append((item["x"], item["y"], item["from_x"], item["from_y"]))
    else:
        segments.append((item["from_x"], item["from_y"], item["x"], item["y"]))
    for rect in zones:
        for seg in segments:
            t = _exit_time_in_rect(item, rect, now, seg)
            if t is not None:
                left = min(left, t)
    return max(0, int(left))


async def _enrich(items: list) -> list:
    """Города отправителей и имена владельцев для целей."""
    owners = {}
    out = []
    for it in items:
        owner_key = it.get("vk_id") or it.get("vk_from")
        owner = owners.get(owner_key)
        if owner is None:
            _o = await db.get_player(owner_key)
            owner = dict(_o) if _o else None
            owners[owner_key] = owner
        if owner is None:
            continue
        fx = owner.get("map_x") if owner.get("map_x") is not None else 100
        fy = owner.get("map_y") if owner.get("map_y") is not None else 100
        it["from_x"], it["from_y"] = fx, fy
        it["owner_name"] = owner.get("name", "Игрок")
        out.append(it)
    return out


async def visible_movements(vk_id: int, player: dict | None = None, now: int = 0):
    """Цели «Походов»: чужие караваны и марши в зоне обзора игрока.

    Возвращает список словарей: {id, kind: 'caravan'|'march'|'expedition',
    owner_name, res, army, cx, cy, tx, ty, eta, in_zone_left, reachable}.
    """
    import time as _t
    now = now or int(_t.time())
    if player is None:
        _p = await db.get_player(vk_id)
        player = dict(_p) if _p else {}
    px = player.get("map_x") if player.get("map_x") is not None else 100
    py = player.get("map_y") if player.get("map_y") is not None else 100
    levels = await db.get_levels(vk_id)
    guild = levels.get("scout_guild", {}).get("level", 0) or 0
    # Без гильдии постоянного обзора нет — только разведанные тракты.
    # «Набат» расширяет обзор тем же множителем, что и дозор в поле (`game/meet`),
    # иначе список «Походов» расходился бы с вестью о чужой рати.
    from game.sciences import recon_multiplier
    r = (int(round(patrol_radius(guild) * recon_multiplier(await db.get_sciences(vk_id))))
         if guild > 0 else 0)
    rects = [(max(0, px - r), max(0, py - r),
              min(199, px + r), min(199, py + r))] \
        if r > 0 else []
    for lx, ly in await db.scouted_locations(vk_id):
        rects.append((lx, ly, lx + 10 - 1, ly + 10 - 1))
    if not rects:
        return []

    transfers = await _enrich(await db.get_active_transfers(now))
    marches = await _enrich([m for m in await db.get_active_marches(now)
                             if m["kind"] in VISIBLE_KINDS])
    # Отряд, идущий к кургану, — такая же рать в поле: дозор видит его путь
    # и его можно перехватить. У самой насыпи он всё равно объявится сам
    # (вести о выходе нет — о ней игроку говорят только его же отряды).
    parties = await _enrich(await db.get_active_expeditions(now))
    my_clan = None
    from db_queries import get_member_clan as _get_clan
    _mc = await _get_clan(vk_id)
    if _mc:
        my_clan = _mc["id"]

    out = []
    for tr in transfers:
        cx, cy = position_of(tr, now)
        if not any(_in_rect(cx, cy, rect) for rect in rects):
            continue
        if tr["vk_from"] == vk_id:
            continue
        tr["owner_clan"] = None
        oclan = await _get_clan(tr["vk_from"])
        if oclan:
            tr["owner_clan"] = oclan["id"]
        reachable = my_clan is None or tr["owner_clan"] is None \
            or int(tr["owner_clan"]) != int(my_clan)
        if reachable and tr["owner_clan"] is not None and my_clan is not None:
            rel = await db.get_diplomacy(my_clan, tr["owner_clan"])
            # Братчина хранит союз как "alliance" — раньше здесь искали "ally",
            # и союзные караваны в «Походах» помечались достижимыми.
            if rel and rel["kind"] in ("ally", "alliance"):
                reachable = False
        out.append({
            "id": tr["id"], "kind": "caravan", "owner_name": tr["owner_name"],
            "owner_vk_id": int(tr["vk_from"]),
            "res": tr.get("res") or {}, "army": {},
            "cx": cx, "cy": cy, "tx": tr["x"], "ty": tr["y"],
            "eta": max(0, tr["ready_at"] - now),
            "in_zone_left": time_left_in_zone(tr, rects, now),
            "reachable": reachable,
        })
    for mch in marches + parties:
        party = mch.get("kind") == "expedition"
        if mch["vk_id"] == vk_id:
            continue
        cx, cy = position_of(mch, now)
        if not any(_in_rect(cx, cy, rect) for rect in rects):
            continue
        mch["owner_clan"] = None
        oclan = await _get_clan(mch["vk_id"])
        if oclan:
            mch["owner_clan"] = oclan["id"]
        reachable = my_clan is None or mch["owner_clan"] is None \
            or int(mch["owner_clan"]) != int(my_clan)
        if reachable and mch["owner_clan"] is not None and my_clan is not None:
            rel = await db.get_diplomacy(my_clan, mch["owner_clan"])
            if rel and rel["kind"] in ("ally", "alliance"):
                reachable = False
        army_txt = {s: c for s, c in (mch.get("army") or {}).items() if c}
        out.append({
            "id": mch["id"], "kind": "expedition" if party else "march",
            "owner_name": mch["owner_name"],
            "owner_vk_id": int(mch["vk_id"]),
            "res": {}, "army": army_txt,
            "cx": cx, "cy": cy, "tx": mch["x"], "ty": mch["y"],
            "eta": max(0, mch["ready_at"] - now),
            "in_zone_left": time_left_in_zone(mch, rects, now),
            "reachable": reachable,
        })
    out.sort(key=lambda t: t["eta"])
    return out


async def find_target_in_radius(targets: list, x: int, y: int, radius: int):
    """Ближайшая видимая и достижимая цель в радиусе от точки."""
    best = None
    best_d = 10 ** 9
    for t in targets:
        if not t["reachable"]:
            continue
        d = abs(t["cx"] - x) + abs(t["cy"] - y)
        if d <= radius and d < best_d:
            best, best_d = t, d
    return best