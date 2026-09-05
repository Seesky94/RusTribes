# -*- coding: utf-8 -*-
"""Особые клетки мира: город/объекты нельзя ставить на Архикурган, углы карты,
владения и лагеря.

Покрывает: random_free_coords (спавн новых игроков, «дальше», рестарт),
is_special_cell, выбор свободного места поверх владений/лагерей, и курганы
патруля (разведки) — они не могут встать на владение, чужой город или лагерь.
"""
import asyncio
import os
import random
import tempfile
from pathlib import Path

import sys
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import db
from game import worldmap
from game.archkurgan import ARCHKURGAN_X, ARCHKURGAN_Y


def test_special_cell_detection():
    assert worldmap.is_special_cell(ARCHKURGAN_X, ARCHKURGAN_Y)
    assert worldmap.is_special_cell(0, 0)
    assert worldmap.is_special_cell(0, worldmap.SIZE - 1)
    assert worldmap.is_special_cell(worldmap.SIZE - 1, 0)
    assert worldmap.is_special_cell(worldmap.SIZE - 1, worldmap.SIZE - 1)
    assert not worldmap.is_special_cell(50, 50)
    assert not worldmap.is_special_cell(ARCHKURGAN_X + 1, ARCHKURGAN_Y)


def test_random_free_coords_never_special():
    random.seed(12345)
    for _ in range(500):
        x, y = worldmap.random_free_coords()
        assert not worldmap.is_special_cell(x, y), (x, y)


def test_random_free_coords_honors_blocked():
    random.seed(999)
    blocked = {(30, 30), (40, 40), (ARCHKURGAN_X, ARCHKURGAN_Y)}
    for _ in range(300):
        x, y = worldmap.random_free_coords(blocked=blocked)
        assert (x, y) not in blocked, (x, y)
        assert not worldmap.is_special_cell(x, y), (x, y)


def test_occupied_world_cells_returns_objects():
    async def run():
        db.DB_PATH = os.path.join(tempfile.mkdtemp(), "special.db")
        await db.init_db()
        await db.create_player(501, "Тест", "polyane")
        await db.create_player(502, "Сосед", "polyane")
        await db.set_coords(501, 10, 10)
        await db.set_coords(502, 60, 60)
        await db.create_wild_estate(20, 20, "pastbishche", 1, int(__import__("time").time()) + 3600)
        await db.spawn_camp(25, 25, 300)
        occupied = await db.get_occupied_world_cells()
        assert (10, 10) in occupied  # город 501
        assert (60, 60) in occupied  # город 502
        assert (20, 20) in occupied  # владение
        assert (25, 25) in occupied  # лагерь
    asyncio.run(run())


def test_patrol_kurgans_avoid_objects():
    """Курганы из разведки не встают на владение, чужой город или лагерь.

    Принудительно подсовываем патрулю занятую клетку: без защиты курган
    лёг бы на объект, с защитой — пропускается и выбирается свободная.
    """
    import random
    from game.sweepers import _patrol_kurgans

    async def run():
        db.DB_PATH = os.path.join(tempfile.mkdtemp(), "special_patrol.db")
        await db.init_db()
        await db.create_player(601, "Тест", "polyane")
        await db.set_coords(601, 50, 50)
        await db.create_player(602, "Сосед", "polyane")
        await db.set_coords(602, 60, 60)
        await db.create_wild_estate(55, 55, "pastbishche", 1, int(__import__("time").time()) + 3600)
        await db.spawn_camp(65, 65, 300)
        occupied = await db.get_occupied_world_cells()
        assert (60, 60) in occupied and (55, 55) in occupied and (65, 65) in occupied

        real_randint = random.randint
        for block, forced in (((50, 50), (55, 55)),   # владение
                              ((60, 60), (60, 60)),   # чужой город
                              ((60, 60), (65, 65))):  # лагерь
            calls = [2]  # принудительно подсунуть (nx, ny) = occupied
            def forced_randint(a, b):
                if calls[0] > 0:
                    calls[0] -= 1
                    return forced[1]
                return real_randint(a, b)
            random.randint = forced_randint
            try:
                found = await _patrol_kurgans(601, [block], 50, 50)
            finally:
                random.randint = real_randint
            discs = await db.get_discoveries(601)
            assert len(discs) >= found, (found, len(discs))
            for d in discs:
                assert (int(d["x"]), int(d["y"])) not in occupied, d
        assert len(discs) >= 3, len(discs)  # каждый прогон нашёл свободное место
    asyncio.run(run())


if __name__ == "__main__":
    test_special_cell_detection()
    test_random_free_coords_never_special()
    test_random_free_coords_honors_blocked()
    test_occupied_world_cells_returns_objects()
    test_patrol_kurgans_avoid_objects()
    print("Особые клетки мира: OK")
