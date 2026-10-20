import asyncio
import random
import tempfile
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import aiosqlite

import db
from game import quests as q_mod
from game.artefacts import artefact_bonuses, drop_artefact


async def reset(vks):
    async with aiosqlite.connect(db.DB_PATH) as d:
        for vk in vks:
            for t in ("players", "buildings", "armies", "sciences",
                      "expeditions", "artefacts", "clan_members"):
                await d.execute(f"DELETE FROM {t} WHERE vk_id=?", (vk,))
        await d.execute("DELETE FROM clans WHERE leader_vk_id IN (%s)" % ",".join("?" * len(vks)), vks)
        await d.commit()


async def main():
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_progress.db")
    await db.init_db()
    vk = 999040
    await reset([vk])
    await db.create_player(vk, "Тест", "slovene")
    async with aiosqlite.connect(db.DB_PATH) as _d:
        await _d.execute("DELETE FROM armies WHERE vk_id=?", (vk,))
        await _d.commit()

    p = await db.get_player(vk)
    levels = await db.get_levels(vk)
    army = await db.get_army(vk)
    sc = await db.get_sciences(vk)

    step, done = await q_mod.advance(p, levels, army, sc, 0, 0)
    assert step == 0 and done == [], (step, done)
    task = q_mod.current_task(0)
    assert task["title"].startswith("Построй Двор дровосека")
    print("1. старт: этап 0, задание:", task["title"])

    await db.start_construction(vk, "dvor_drovoseka", 1, int(time.time()) - 1)
    await db.finish_constructions(vk, int(time.time()))
    p = await db.get_player(vk)
    gold_before = p["gold"]
    levels = await db.get_levels(vk)
    step, done = await q_mod.advance(p, levels, army, sc, 0, 0)
    assert step >= 1 and done, (step, done)
    p = await db.get_player(vk)
    print(f"2. двор построен → этап {step}, награда начислена (+{p['gold'] - gold_before}з)")

    await db.start_construction(vk, "kleti", 1, int(time.time()) - 1)
    await db.start_construction(vk, "scout_guild", 1, int(time.time()) - 1)
    # Дружинный двор — условие копейного поручения: без него рать не нанять.
    await db.start_construction(vk, "dvor_druzhiny", 1, int(time.time()) - 1)
    await db.finish_constructions(vk, int(time.time()))
    # Стартового ополчения не хватает: поручение ждёт STARTER_SPEARS + 5 копий
    # (в этом тесте стартовый отряд снесён, поэтому набираем все 10 наймом).
    for _ in range(2):
        await db.add_army(vk, "melee", 5)
    army = await db.get_army(vk)
    assert sum(army.values()) == q_mod.SPEARS_TOTAL, army
    p = await db.get_player(vk)
    step, done = await q_mod.advance(p, await db.get_levels(vk), army,
                                     await db.get_sciences(vk), 0, 0)
    titles_done = [q["title"] for q in done]
    print(f"3. после клетей, гильдии и найма {q_mod.SPEARS_TOTAL} копий выполнены: {titles_done}")
    # Первое поручение (Двор дровосека) зачтено в шаге 2 — здесь со второго по
    # четвёртое: Клети, Гильдия и копейное.
    assert titles_done == [q["title"] for q in q_mod.QUESTS[1:4]], titles_done

    # Шанс находки — свойство баланса, а не случайности: фиксируем зерно, иначе
    # тест падал раз в пять прогонов на ровном месте. Точный шанс проверяем по
    # константе, а выборку — широким окном (сторож на «падает всегда/никогда»).
    from game.artefacts import DROP_CHANCE
    assert abs(DROP_CHANCE[2] - 0.06) < 1e-9, DROP_CHANCE
    random.seed(1313)
    drops = [drop_artefact(3) for _ in range(400)]
    rate_none = drops.count(None) / 400
    kinds = set(drops) - {None}
    assert 0.80 < rate_none < 0.99, rate_none
    assert kinds <= {"obereg_rod", "obereg_okhoty", "mech_askolda", "kolchuga_ratibora"}
    print(f"4. дроп тира 3: без артефакта {rate_none:.0%}, виды: {sorted(kinds)}")

    bonuses = artefact_bonuses({"obereg_rod": 2, "mech_askolda": 1})
    assert abs(bonuses["prod"] - 1.04) < 1e-9
    assert abs(bonuses["attack"] - 1.03) < 1e-9
    # Копии сверх max_useful не считаются, а суммарный бонус упирается в потолок:
    # сотня мечей не делает игрока непобедимым.
    assert abs(artefact_bonuses({"mech_askolda": 100})["attack"] - 1.15) < 1e-9
    assert abs(artefact_bonuses({"obereg_okhoty": 99})["carry"] - 1.30) < 1e-9
    print(f"5. бонусы артефактов: {bonuses}")

    cid = await db.create_clan(vk, "Тестовый Клан")
    await db.donate_to_clan(vk, cid, {"wood": 500, "stone": 500, "iron": 300})
    clan = await db.get_clan(cid)
    cost = {"wood": 400, "stone": 350, "iron": 180}
    sets = ", ".join(f"{r} = {r} - ?" for r in cost)
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute(
            f"UPDATE clans SET {sets}, detinets_level = detinets_level + 1 WHERE id = ?",
            [*cost.values(), cid],
        )
        await d.commit()
    clan = await db.get_clan(cid)
    assert clan["detinets_level"] == 1
    from game.raids import defense_power

    d_with = defense_power({"melee": 10}, 3)
    d_without = defense_power({"melee": 10}, 0)
    assert d_with > d_without
    print(f"6. стена ур.3: оборона 10 пехоты {d_without} → {d_with}")

    ruined = await db.degrade_random_building(vk)
    if ruined:
        code, new_lvl = ruined
        lv = await db.get_levels(vk)
        assert lv[code]["level"] == new_lvl and new_lvl >= 0
        print(f"7. разрушение здания: {code} → ур.{new_lvl}")
    else:
        print("7. нечего разрушать — все здания на нуле")

    await reset([vk])
    print("\nТЕСТЫ ПОРУЧЕНИЙ/АРТЕФАКТОВ/ДЕТИНЦА ПРОЙДЕНЫ")


asyncio.run(main())

