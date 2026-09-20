# -*- coding: utf-8 -*-
"""Мыто: пошлина с чужой добычи, что шла мимо твоих земель.

Наука «Мыто» даёт владельцу земли долю с чужого обоза, который возвращается
из набега через его владения. Пошлина берётся не из воздуха: рейдер везёт на
склад меньше, а разницу получает хозяин земли — за то, что чужая рать шла по
его тракту. Владелец с полем у самой дороги, но без таможни, не берёт ничего:
число земель тут ни при чём, решает наука.

Дорога считается отрезком: от места, где рать брала добычу (`march.x/y`), до
её города. Владение берёт пошлину, если стоит не дальше `MYTO_RADIUS` клеток
от этой дороги. Числа — в `game/balance.py`.
"""
import db
from game.balance import MYTO_RADIUS, MYTO_SHARE


def point_to_segment(px: float, py: float, ax: float, ay: float,
                     bx: float, by: float) -> float:
    """Расстояние от точки до отрезка — в клетках, дробное."""
    dx, dy = bx - ax, by - ay
    length2 = dx * dx + dy * dy
    if length2 <= 0:
        return ((px - ax) ** 2 + (py - ay) ** 2) ** 0.5
    t = ((px - ax) * dx + (py - ay) * dy) / length2
    t = max(0.0, min(1.0, t))
    cx, cy = ax + dx * t, ay + dy * t
    return ((px - cx) ** 2 + (py - cy) ** 2) ** 0.5


def road_passes_land(seg: tuple, points: list, radius: float | None = None) -> bool:
    """Идёт ли дорога seg мимо хотя бы одной из точек-владений."""
    radius = MYTO_RADIUS if radius is None else radius
    (ax, ay), (bx, by) = seg
    return any(point_to_segment(px, py, ax, ay, bx, by) <= radius
               for px, py in points)


def split_duty(loot: dict, owners: int, share: float | None = None) -> tuple:
    """Делит пошлину с добычи: (что забрали, что осталось рейдеру).

    Доля берётся с каждого ресурса, а десяток рук делит её поровну — пошлина
    не растёт от того, что вдоль дороги стоит больше одного хозяина.
    """
    share = MYTO_SHARE if share is None else share
    owners = max(1, int(owners or 1))
    taken: dict = {}
    left: dict = {}
    for res, amount in (loot or {}).items():
        amount = int(amount or 0)
        if amount <= 0:
            continue
        part = int(amount * share)
        if part <= 0:
            left[res] = amount
            continue
        taken[res] = part
        left[res] = amount - part
    return taken, left


async def _lands(vk_id: int) -> list:
    """Где у игрока земля: его город и его владения."""
    points = []
    raw = await db.get_player(vk_id)
    player = dict(raw) if raw else {}
    if player.get("map_x") is not None and player.get("map_y") is not None:
        points.append((int(player["map_x"]), int(player["map_y"])))
    for estate in await db.get_estates(vk_id):
        if estate.get("x") is not None and estate.get("y") is not None:
            points.append((int(estate["x"]), int(estate["y"])))
    return points


async def owners_on_road(carrier_vk: int, seg: tuple,
                         radius: float | None = None) -> list:
    """Кто берёт мыто с этой дороги: хозяева земли с наукой, кроме самого рейдера."""
    out = []
    for owner in await db.get_science_owners("myto"):
        if int(owner) == int(carrier_vk):
            continue
        if road_passes_land(seg, await _lands(int(owner)), radius):
            out.append(int(owner))
    return out


async def collect(carrier_vk: int, seg: tuple, loot: dict) -> tuple:
    """Собирает мыто с чужой добычи на дороге.

    Возвращает (что осталось рейдеру, {кому: сколько ушло}). Пустые словари —
    если пошлины некому платить или добычи нет.
    """
    if not loot:
        return loot, {}
    owners = await owners_on_road(carrier_vk, seg)
    if not owners:
        return loot, {}
    taken, left = split_duty(loot, len(owners))
    if not taken:
        return left, {}
    per_owner = {r: [] for r in taken}
    for i, owner in enumerate(owners):
        for res, part in taken.items():
            base, rem = divmod(part, len(owners))
            per_owner[res].append(base + (1 if i < rem else 0))
    shares = {}
    for i, owner in enumerate(owners):
        part = {res: per_owner[res][i] for res in taken if per_owner[res][i] > 0}
        if part:
            shares[owner] = part
    return left, shares
