# -*- coding: utf-8 -*-
"""Слава города: из чего складывается рейтинг и что его не накручивает.

Раньше рейтинг считал серебро по ОСТАТКУ в казне (× 20), и ратные списки
мерили не развитие, а бережливость: у двух городов с одинаковой застройкой
разница в сотню тысяч очков зависела только от того, кто не тратил серебро.
Теперь славу даёт ДОБЫТОЕ за всю службу серебро и внешние владения.
"""
import asyncio
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import aiosqlite

import db
from game import ranks


async def by_earned(vk, t0):
    """Добытое серебро, как его читает рейтинг."""
    p = await db.get_player(vk)
    return dict(p)["silver_earned"]


async def main():
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "rating_terms.db")
    await db.init_db()

    vk = 999600
    await db.create_player(vk, "Строитель", "polyane")
    levels = await db.get_levels(vk)
    learned = await db.get_sciences(vk)
    base = ranks.compute_rating(await db.get_player(vk), levels, learned, [])
    # Стартовые постройки (Городище и Избы) славу дают, стартовый капитал — нет.
    assert 0 < base < ranks.TITLES[1][1], f"стартовый рейтинг {base}"

    # 1. Серебро в казне славы не даёт — значит, и копить ради списка нечего.
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("UPDATE players SET silver = 100000 WHERE vk_id=?", (vk,))
        await d.commit()
    bank = ranks.compute_rating(await db.get_player(vk), levels, learned, [])
    assert bank == base, f"серебро в казне дало славу: {bank - base}"
    print(f"1. 100000 серебра в казне дали славы: {bank - base} (ждали 0)")

    # 2. Добыча серебра славу даёт — тик владений пишет остаток целиком,
    #    счётчик должен взять ровно прирост.
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("UPDATE players SET silver = 5 WHERE vk_id=?", (vk,))
        await d.commit()
    p = dict(await db.get_player(vk))
    incoming = {k: p[k] for k in ("gold", "wood", "grain", "stone", "iron")}
    incoming["silver"] = p["silver"] + 40     # варница принесла 40
    await db.save_resources(vk, incoming)
    earned = await by_earned(vk, base)
    assert earned == 40, f"доход тика учтён как {earned}, ждали 40"
    tick_rating = ranks.compute_rating(await db.get_player(vk), levels, learned, [])
    assert tick_rating == base + 40
    print(f"2. тик владений (серебро 5 → 45): добыто {earned}, слава {tick_rating}")

    # 3. Трата серебра славу не срезает — это и было главной бедой.
    # Выкуп витязя теперь заявка на самого павшего (без него не списывает),
    # поэтому трату делаем настоящим стоком — проверяется всё равно расход.
    assert await db.spend_resources(vk, {"silver": 30}, kind="hero", note="выкуп витязя")
    after_spend = ranks.compute_rating(await db.get_player(vk), levels, learned, [])
    assert after_spend == tick_rating, "трата серебра срезала славу"
    print(f"3. выкуп витязя за 30: в казне {dict(await db.get_player(vk))['silver']}, "
          f"слава та же {after_spend}")

    # 4. Владения: тир владения и тройной вес серебряного промысла.
    await db.add_estate(vk, "vyrubka", 1, 51, 51)
    await db.add_estate(vk, "kop", 3, 52, 52)
    await db.add_estate(vk, "varnitsa", 2, 53, 53)
    estates = await db.get_estates(vk)
    lands = ranks.estate_rating(estates)
    expect = (ranks.ESTATE_RATING_BY_TIER[1]
              + ranks.ESTATE_RATING_BY_TIER[3]
              + ranks.ESTATE_RATING_BY_TIER[2] * ranks.SILVER_ESTATE_MULT)
    assert lands == expect, f"владения дали {lands}, ждали {expect}"
    with_lands = ranks.compute_rating(await db.get_player(vk), levels, learned, estates)
    assert with_lands == after_spend + expect
    print(f"4. три владения (I + III + варница II) дали славы: {lands}")

    # 5. Казна братчины не превращается в добычу по кругу.
    clan_id = await db.create_clan(vk, "Проверка")
    if isinstance(clan_id, dict):
        clan_id = clan_id["id"]
    before = await by_earned(vk, base)
    await db.donate_to_clan(vk, clan_id, {"silver": 10})
    await db.clan_payout(clan_id, vk, {"silver": 10})
    after = await by_earned(vk, base)
    assert after == before, f"казна накрутила добытое серебро: {before} → {after}"
    print(f"5. взнос в казну и выдача назад: добыто {before} → {after} (ждали без роста)")

    # 6. Владелец серебряного промысла обгоняет копителя: у обоих одинаковая
    #    застройка, но у одного три варницы, а у другого запас в казне.
    vk2 = 999601
    await db.create_player(vk2, "Копитель", "slovene")
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("UPDATE players SET silver = 50000 WHERE vk_id=?", (vk2,))
        await d.commit()
    builder = ranks.compute_rating(await db.get_player(vk), levels, learned, estates)
    hoarder = ranks.compute_rating(await db.get_player(vk2), levels, learned, [])
    assert builder > hoarder, f"копитель ({hoarder}) обошёл владельца земель ({builder})"
    print(f"6. земли {builder} против казны 50000 серебра {hoarder}: OK")

    # 7. Миграция: у старой базы счётчика нет — засеваем остатком,
    #    чтобы прошлое серебро не пропало и списки не поехали.
    old_path = os.path.join(tempfile.mkdtemp(), "legacy.db")
    async with aiosqlite.connect(old_path) as d:
        await d.execute(
            "CREATE TABLE players (vk_id INTEGER PRIMARY KEY, name TEXT NOT NULL,"
            " nation TEXT NOT NULL, gold INTEGER NOT NULL, wood INTEGER NOT NULL,"
            " grain INTEGER NOT NULL, stone INTEGER NOT NULL, iron INTEGER NOT NULL,"
            " silver INTEGER NOT NULL)"
        )
        await d.execute(
            "INSERT INTO players (vk_id, name, nation, gold, wood, grain, stone, iron, silver)"
            " VALUES (1, 'Ветеран', 'polyane', 0, 0, 0, 0, 0, 137)"
        )
        await d.commit()
    db.DB_PATH = old_path
    await db.init_db()
    p_old = dict(await db.get_player(1))
    assert p_old["silver_earned"] == 137, p_old["silver_earned"]
    print(f"7. миграция старой базы: остаток 137 → добыто {p_old['silver_earned']}")

    print("\nТЕСТЫ СЛАГАЕМЫХ СЛАВЫ ПРОЙДЕНЫ")


asyncio.run(main())
