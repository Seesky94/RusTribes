# -*- coding: utf-8 -*-
"""Скорость походов игрока: свитки, науки и общий тракт братчины.

Один множитель на все марши. Раньше каждый экран брал `game.scrolls.speed_mult`
сам, и любой новый источник ускорения (например, тракт братчины) пришлось бы
вписывать в каждый из них; теперь источники сходятся здесь, а экраны читают
одно число.
"""

import time

import config
import db
from game import worldmap


async def speed_mult(vk_id: int) -> float:
    """Во сколько раз быстрее идёт поход: свиток, тракт братчины и указ.

    Множители перемножаются, а не складываются: 40% от свитка и 15% от тракта
    дают ×0.51, а не ×0.45 — так ускорения не складываются в дармовую дорогу.
    Указ «Гонцы» — третий источник, и он входит сюда же: походы и разведка
    идут одной дорогой, второго места для ускорения марша в игре нет.
    """
    from game import decrees, scrolls

    mult = await scrolls.speed_mult(vk_id)
    mult *= decrees.march_mult(await decrees.active(vk_id))
    bonus = float((await db.keep_bonuses(vk_id)).get("march") or 0.0)
    if bonus:
        mult *= max(0.4, 1.0 - bonus)
    return mult


async def travel_eta(vk_id: int, from_x, from_y, x, y, army=None) -> int:
    """Когда рать дойдёт из (from_x;from_y) в (x;y) походным ходом.

    Одна точка счёта на все сборы и походы: срок берётся по расстоянию, составу
    рати и ускорениям владельца — без неё каждый экран считал бы своё.
    """
    return int(time.time()) + worldmap.travel_seconds(
        from_x, from_y, x, y,
        config.MARCH_BASE_ATTACK, config.MARCH_PER_DIST_ATTACK,
        speed_mult=await speed_mult(vk_id), army=army)
