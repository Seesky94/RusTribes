# -*- coding: utf-8 -*-
"""Витрина: как стена показана в чужих экранах после правки.

Дозор, карточка города и весть о выступлении дают стену одной строкой;
разбор перков остался только в карточке своего здания.
Запуск: python scripts/show_wall_lines.py
"""
import asyncio
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import db
from screens import attacks, expeditions
from screens.construction import building_parameter_text
from game.buildings import BUILDING_BY_CODE
from game.wall import wall_glance, wall_hp

WATCHER, TARGET = 999701, 999702


async def main():
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "show_wall_lines.db")
    await db.init_db()
    await db.create_player(WATCHER, "Дозорный", "polyane")
    await db.set_coords(WATCHER, 50, 50)
    await db.create_player(TARGET, "Анастасия", "polyane")
    await db.set_coords(TARGET, 55, 55)
    await db.set_city_name(TARGET, "Шчучыншынчына")
    await db.add_army(TARGET, "melee", 1200)
    await db.start_construction(TARGET, "chastokol", 10, 1)
    await db.finish_constructions(TARGET, 2)

    print("=" * 72)
    print("ДОЗОР (разведка птицами)")
    print("=" * 72)
    print(await expeditions.build_scout_report(WATCHER, 55, 55))

    print()
    print("=" * 72)
    print("КАРТОЧКА ГОРОДА (чужая)")
    print("=" * 72)
    print("\n".join(await attacks._wall_block(TARGET, glance=True)))

    print()
    print("=" * 72)
    print("ОЦЕНКИ ДОЗОРА ПО ВСЕМ УРОВНЯМ")
    print("=" * 72)
    for level in range(1, 11):
        print("{:<5} {}".format(wall_hp(level), wall_glance(wall_hp(level))))

    print()
    print("=" * 72)
    print("КАРТОЧКА СВОЕГО ЗДАНИЯ (здесь разбор перков остался)")
    print("=" * 72)
    print(building_parameter_text(BUILDING_BY_CODE["chastokol"], 10, "polyane"))


if __name__ == "__main__":
    asyncio.run(main())
