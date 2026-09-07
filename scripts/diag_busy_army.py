# -*- coding: utf-8 -*-
"""Живая база: армия / занятое / свободное войско по всем игрокам."""
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


async def main():
    import db
    for p in await db.get_all_players():
        vid = p["vk_id"]
        army = await db.get_army(vid)
        if not army:
            continue
        busy = await db.get_army_busy(vid)
        marches = await db.get_marches(vid)
        exps = await db.get_expeditions(vid)
        free = {s: army.get(s, 0) - busy.get(s, 0) for s in army if army.get(s, 0) - busy.get(s, 0) > 0}
        if free and not marches and not exps:
            print("=== vk", vid, p.get("name"))
            print("  army:", army)
            print("  busy:", busy)
            print("  free:", free)
            print("  marches:", marches)
            print("  expeditions:", [(e.get("tier"), e.get("army") or e.get("army_json")) for e in exps])


asyncio.run(main())
