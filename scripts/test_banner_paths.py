# -*- coding: utf-8 -*-
"""Выдача знамён по всем шести путям статов.

Каждое знамя рати выдаётся в tick.collect по своему пути: победы,
экспедиции, владения, рынок, гарнизоны, рейтинг. Этот тест прогоняет
каждый путь и проверяет, что коллекция реально пополняется —
чтобы «11 знамён, коллекция 0/11» не вернулся.
"""
import asyncio
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import aiosqlite

import db
from game.tick import collect
from screens.common import _as_dict


async def _fresh(vk: int, name: str) -> None:
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("DELETE FROM players WHERE vk_id=?", (vk,))
        await d.execute("DELETE FROM armies WHERE vk_id=?", (vk,))
        await d.execute("DELETE FROM buildings WHERE vk_id=?", (vk,))
        await d.execute("DELETE FROM sciences WHERE vk_id=?", (vk,))
        await d.execute("DELETE FROM garrisons WHERE owner_vk_id=?", (vk,))
        await d.execute("DELETE FROM estates WHERE vk_id=?", (vk,))
        await d.commit()
    await db.create_player(vk, name, "polyane")


async def _collect(vk: int):
    p = await db.get_player(vk)
    await collect(_as_dict(p))
    return await db.get_banners(vk)


async def main():
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_banner_paths.db")
    await db.init_db()

    # 1. Путь «победы»: wins=1 → «Первый стяг».
    await _fresh(101, "Победитель")
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("UPDATE players SET wins = 1 WHERE vk_id=101")
        await d.commit()
    banners = await _collect(101)
    assert "pervaya" in banners, banners
    print("1. победы (wins=1) → «Первый стяг»: OK")

    # 2. Путь «экспедиции»: expeditions_done=1 → «Кладоискатель».
    await _fresh(102, "Копатель")
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("UPDATE players SET expeditions_done = 1 WHERE vk_id=102")
        await d.commit()
    banners = await _collect(102)
    assert "kladoiskatel" in banners, banners
    print("2. экспедиции (expeditions_done=1) → «Кладоискатель»: OK")

    # 3. Путь «владения»: одно владение → «Вотчинник».
    await _fresh(103, "Вотчинник")
    await db.add_estate(103, "pastbishche", 1, x=7, y=7)
    banners = await _collect(103)
    assert "votchinnik" in banners, banners
    print("3. владения (1 объект) → «Вотчинник»: OK")

    # 4. Путь «рынок»: 10 операций → «Купец».
    await _fresh(104, "Купец")
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("UPDATE players SET market_trades = 10 WHERE vk_id=104")
        await d.commit()
    banners = await _collect(104)
    assert "kupec" in banners, banners
    print("4. рынок (10 операций) → «Купец»: OK")

    # 5. Путь «гарнизоны»: 100 воинов в гарнизонах → «Страж».
    await _fresh(105, "Страж")
    await db.add_garrison(105, 11, 11, {"melee": 100})
    banners = await _collect(105)
    assert "strazh" in banners, banners
    print("5. гарнизоны (100 воинов) → «Страж»: OK")

    # 6. Путь «рейтинг»: добытое серебро даёт славу, 9000 → «Княжий стяг».
    await _fresh(106, "Князь")
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("UPDATE players SET silver_earned = 9000 WHERE vk_id=106")
        await d.commit()
    banners = await _collect(106)
    assert "knyaz" in banners, banners
    print("6. рейтинг (добыто 9000 серебра → 9000 очков) → «Княжий стяг»: OK")

    # 7. Отсутствие подвигов — коллекция пуста (кроме «Знамя Орды», оно за падение).
    await _fresh(107, "Новичок")
    banners = await _collect(107)
    assert not banners, banners
    print("7. без подвигов знамён нет: OK")

    print("\nТЕСТ ВЫДАЧИ ЗНАМЁН ПО ПУТЯМ ПРОЙДЕН")


asyncio.run(main())