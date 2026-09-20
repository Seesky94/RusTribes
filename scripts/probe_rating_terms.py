# -*- coding: utf-8 -*-
"""Рейтинг по слагаемым: застройка, науки, добытое серебро, владения.

Работает на КОПИИ живой базы: считает старую формулу (серебро по остатку × 20)
и новую (серебро по добытому × 1 + владения по тиру), показывает, как
переставится список, и заодно проверяет, что миграция счётчика сработала.
"""
import asyncio
import os
import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import aiosqlite

import db
from game.buildings import BUILDINGS
from game.ranks import (
    SCIENCE_RATING, SILVER_RATING, _building_cost_sum, _field, estate_rating,
    title_for,
)


def legacy_rating(player, levels, learned):
    """Формула до правки: серебро по остатку в казне, владений нет."""
    rating = 0
    for b in BUILDINGS:
        lvl = levels.get(b.code, {}).get("level", 0)
        rating += _building_cost_sum(b) * 0.5 * lvl
    rating += len(learned) * SCIENCE_RATING
    rating += (player["silver"] or 0) * 20
    return int(rating)


async def main():
    src = os.environ.get("PROBE_SOURCE_DB") or "data/game.db"
    tmp = os.path.join(tempfile.mkdtemp(), "probe_rating.db")
    shutil.copy(src, tmp)
    db.DB_PATH = tmp
    await db.init_db()

    rows = []
    for vk in await db.get_players_ids():
        p = await db.get_player(vk)
        if not p:
            continue
        p = dict(p)
        levels = await db.get_levels(vk)
        learned = await db.get_sciences(vk)
        estates = await db.get_estates(vk)
        buildings = sum(_building_cost_sum(b) * 0.5 *
                        (levels.get(b.code, {}).get("level", 0) or 0) for b in BUILDINGS)
        sciences = len(learned) * SCIENCE_RATING
        earned = _field(p, "silver_earned") * SILVER_RATING
        lands = estate_rating(estates)
        new = int(buildings + sciences + earned + lands)
        rows.append({
            "vk": vk, "city": p.get("city_name") or "Новое городище",
            "name": p.get("name") or "Игрок", "buildings": buildings,
            "sciences": sciences, "earned": earned, "silver": p["silver"] or 0,
            "lands": lands, "new": new, "estates": len(estates),
            "old": legacy_rating(p, levels, learned),
        })

    rows.sort(key=lambda r: -r["new"])
    print("=== НОВЫЙ РЕЙТИНГ (серебро по добытому × {}, владения по тиру) ===".format(SILVER_RATING))
    print("%-22s %-11s %7s %7s %7s %8s %7s %9s %7s %s" % (
        "город", "имя", "стройка", "науки", "серебро", "(остаток)", "земли",
        "рейтинг", "старый", "чин"))
    for r in rows[:14]:
        print("%-22s %-11s %7.0f %7.0f %7.0f %8d %7.0f %9d %7d %s" % (
            r["city"][:22], r["name"][:11], r["buildings"], r["sciences"],
            r["earned"], r["silver"], r["lands"], r["new"], r["old"],
            title_for(r["new"])))

    print()
    print("=== ПОРЯДОК ДО ПРАВКИ (по остатку серебра) ===")
    for i, r in enumerate(sorted(rows, key=lambda x: -x["old"])[:10], 1):
        print("%2d. %-22s %-11s %7d  (серебро даёт %d)" % (
            i, r["city"][:22], r["name"][:11], r["old"], r["silver"] * 20))

    print()
    print("=== ВКЛАД ДОБЫТОГО СЕРЕБРА В НОВЫЙ РЕЙТИНГ ===")
    for r in rows[:8]:
        share = 100 * r["earned"] / max(1, r["new"])
        print("  %-22s %6d из %6d — %4.1f%%" % (r["city"][:22], r["earned"], r["new"], share))

    print()
    print("=== ВЛАДЕНИЯ ===")
    for r in rows[:8]:
        est = await db.get_estates(r["vk"])
        by_tier = {}
        for e in est:
            t = max(1, min(3, int(_field(e, "tier", 1) or 1)))
            by_tier[t] = by_tier.get(t, 0) + 1
        print("  %-22s всего %2d %-28s славы %5.0f" % (
            r["city"][:22], r["estates"], str(sorted(by_tier.items())), r["lands"]))

    print()
    print("=== СВЕРКА МИГРАЦИИ ===")
    async with aiosqlite.connect(tmp) as d:
        cur = await d.execute("SELECT COUNT(*) FROM players")
        total = (await cur.fetchone())[0]
        cur = await d.execute("SELECT COUNT(*) FROM players WHERE silver_earned = silver")
        seeded = (await cur.fetchone())[0]
    print("игроков {}, с засеянным счётчиком (= остаток) {}".format(total, seeded))
    print("в рабочей базе (эталон, из которого копировали) серебра у топ-1:",
          rows and max(r["silver"] for r in rows))


asyncio.run(main())
