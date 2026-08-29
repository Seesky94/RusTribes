import asyncio
import os
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import aiosqlite

import config
import db
import main as game_main

db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_attack_kinds.db")


async def reset(vks):
    async with aiosqlite.connect(db.DB_PATH) as d:
        for t in ("players", "buildings", "armies", "sciences", "transfers",
                  "scouts", "patrols", "spies", "trainings", "researches",
                  "expeditions", "marches", "garrisons", "estates", "raid_log",
                  "market_orders"):
            col = {"market_orders": "seller_vk_id", "transfers": "vk_from",
                   "garrisons": "owner_vk_id"}.get(t, "vk_id")
            for vk in vks:
                await d.execute(f"DELETE FROM {t} WHERE {col}=?", (vk,))
        await d.commit()


async def make_player(vk, name, x, y):
    await db.create_player(vk, name, "polyane")
    await db.set_coords(vk, x, y)


async def do_march(vk_from, x, y, army, kind):
    await db.start_march(vk_from, x, y, army, int(time.time()) - 1, kind=kind)
    march = await db.get_march(vk_from)
    assert march is not None
    await game_main.resolve_march(march)


async def main():
    await db.init_db()
    va, vb, vc = 999051, 999052, 999053
    await reset([va, vb, vc])

    # --- 1. Грабёж: 50% казны (в пределах обоза), без боя за 2/день на старте ---
    await make_player(va, "Грабарь", 20, 20)
    await make_player(vb, "Жертва", 22, 22)
    await db.add_army(va, "melee", 100)
    await db.add_army(va, "carrier", 2)  # обоз 350 + 240 = 590
    await db.add_army(vb, "melee", 1)
    await db.save_resources(vb, {"gold": 1000, "wood": 1000, "grain": 1000,
                                 "stone": 1000, "iron": 1000})
    gold_before = (await db.get_player(va))["gold"]
    await do_march(va, 22, 22, {"melee": 100, "carrier": 2}, "rob")
    pa = await db.get_player(va)
    pb = await db.get_player(vb)
    gained = pa["gold"] - gold_before
    assert 400 <= gained <= 520, f"грабёж дал {gained} золота (ожидали ~500)"
    assert pb["gold"] <= 1000 - 400, f"жертва потеряла казну: {pb['gold']}"
    print(f"1. грабёж: +{gained} золота, казна жертвы {pb['gold']}: OK")

    # --- 2. Захват рабов: полон -> долг населения + золото ---
    await reset([va, vb])
    await make_player(va, "Работорговец", 20, 20)
    await make_player(vb, "Деревня", 22, 22)
    await db.add_army(va, "melee", 80)
    await db.add_army(vb, "melee", 1)
    gold_before = (await db.get_player(va))["gold"]
    await do_march(va, 22, 22, {"melee": 80}, "slaves")
    pb = await db.get_player(vb)
    pa = await db.get_player(va)
    pop = 120 + 80 + 20  # изба ур.1 + городище ур.1
    debt = pb["population_debt"] or 0
    assert 0 < debt <= pop * config.SLAVE_SHARE + 1, f"долг населения {debt}"
    expected_gold = int(pop * config.SLAVE_SHARE) * config.SLAVE_GOLD_PER
    assert pa["gold"] - gold_before >= expected_gold - 30, f"золото за полон: {pa['gold'] - gold_before}"
    print(f"2. рабы: полон {debt} жителей, +{pa['gold'] - gold_before} золота: OK")

    # --- 3. Разрушение: здания снижаются на уровень, городище цело ---
    await reset([va, vb])
    await make_player(va, "Разрушитель", 20, 20)
    await make_player(vb, "Строитель", 22, 22)
    await db.start_construction(vb, "izby", 3, int(time.time()) - 1)
    await db.finish_constructions(vb, int(time.time()))
    await db.start_construction(vb, "kleti", 2, int(time.time()) - 1)
    await db.finish_constructions(vb, int(time.time()))
    await db.add_army(va, "melee", 200)
    await db.add_army(vb, "melee", 1)
    lvl_before = {c: d["level"] for c, d in (await db.get_levels(vb)).items()}
    await do_march(va, 22, 22, {"melee": 200}, "demolish")
    lvl_after = {c: d["level"] for c, d in (await db.get_levels(vb)).items()}
    total_before, total_after = sum(lvl_before.values()), sum(lvl_after.values())
    assert total_after < total_before, "здания не пострадали при разрушении"
    assert lvl_after["gorodishe"] == lvl_before["gorodishe"], "городище сломали!"
    print(f"3. разрушение: сумма уровней {total_before} → {total_after}, городище цело: OK")

    # --- 4. Гарнизон подмоги защищает город ---
    await reset([va, vb, vc])
    await make_player(va, "Атакующий", 20, 20)
    await make_player(vb, "Защитник", 22, 22)
    await make_player(vc, "Союзник", 24, 22)
    await db.add_army(va, "melee", 100)
    await db.add_army(vb, "melee", 5)
    await db.add_army(vc, "melee", 10)
    await db.add_garrison(vc, 22, 22, {"melee": 10})
    g_before = sum(sum(g["army"].values()) for g in await db.get_garrisons_at(22, 22))
    await do_march(va, 22, 22, {"melee": 100}, "attack")
    g_after = sum(sum(g["army"].values()) for g in await db.get_garrisons_at(22, 22))
    assert g_after <= g_before, "гарнизон не участвовал в обороне или вырос"
    assert g_after <= 10, f"гарнизон должен нести потери: {g_after}"
    print(f"4. гарнизон {g_before} → {g_after} воинов после боя: OK")

    # --- 5. Подмога реально усиливает оборону города ---
    # Без гарнизона атака проходит и казна страдает...
    await reset([va, vb, vc])
    await make_player(va, "Атакующий", 20, 20)
    await make_player(vb, "Защитник", 22, 22)
    await make_player(vc, "Союзник", 24, 22)
    await db.add_army(va, "melee", 40)
    await db.add_army(vb, "melee", 5)
    await db.save_resources(vb, {"gold": 1000, "wood": 0, "grain": 0,
                                 "stone": 0, "iron": 0})
    gold_no_help = (await db.get_player(vb))["gold"]
    await do_march(va, 22, 22, {"melee": 40}, "attack")
    gold_after = (await db.get_player(vb))["gold"]
    assert gold_after < gold_no_help, "без подмоги город должен быть разграблен"
    # ...а с большим гарнизоном подмоги — отбивается.
    await reset([va, vb, vc])
    await make_player(va, "Атакующий", 20, 20)
    await make_player(vb, "Защитник", 22, 22)
    await make_player(vc, "Союзник", 24, 22)
    await db.add_army(va, "melee", 40)
    await db.add_army(vb, "melee", 5)
    await db.save_resources(vb, {"gold": 1000, "wood": 0, "grain": 0,
                                 "stone": 0, "iron": 0})
    await db.add_garrison(vc, 22, 22, {"melee": 60})
    gold_with_help = (await db.get_player(vb))["gold"]
    await do_march(va, 22, 22, {"melee": 40}, "attack")
    assert (await db.get_player(vb))["gold"] == gold_with_help, \
        "с подмогой город должен устоять"
    print(f"5. подмога: без гарнизона −{gold_no_help - gold_after}, с гарнизоном −0: OK")

    # --- 6. Налёт: своя доля добычи (30%), не тратит лимит грабежей ---
    await reset([va, vb, vc])
    await make_player(va, "Налётчик", 20, 20)
    await make_player(vb, "Купец", 22, 22)
    await db.add_army(va, "melee", 100)
    await db.add_army(va, "carrier", 2)  # обоз 350 + 240 = 590
    await db.add_army(vb, "melee", 1)
    await db.save_resources(vb, {"gold": 1000, "wood": 0, "grain": 0,
                                 "stone": 0, "iron": 0})
    gold_before = (await db.get_player(va))["gold"]
    await do_march(va, 22, 22, {"melee": 100, "carrier": 2}, "raid")
    gained = (await db.get_player(va))["gold"] - gold_before
    assert 250 <= gained <= 350, f"налёт дал {gained} золота (ожидали ~300)"
    assert await db.count_recent_raids(va, 22, 22, 24 * 3600) == 0, \
        "налёт не должен считаться грабежом"
    print(f"6. налёт: +{gained} золота (30%), лимит грабежей не тронут: OK")

    # --- 7. Осада: малая добыча (10%), усиленный удар ---
    await reset([va, vb, vc])
    await make_player(va, "Осаждающий", 20, 20)
    await make_player(vb, "Крепость", 22, 22)
    await db.add_army(va, "melee", 100)
    await db.add_army(va, "carrier", 2)
    await db.add_army(vb, "melee", 1)
    await db.save_resources(vb, {"gold": 1000, "wood": 0, "grain": 0,
                                 "stone": 0, "iron": 0})
    gold_before = (await db.get_player(va))["gold"]
    await do_march(va, 22, 22, {"melee": 100, "carrier": 2}, "siege")
    gained = (await db.get_player(va))["gold"] - gold_before
    assert 50 <= gained <= 150, f"осада дала {gained} золота (ожидали ~100)"
    print(f"7. осада: +{gained} золота (10%), множитель ×1.15: OK")

    # --- 8. Множители применяются к силе удара ---
    from game.battle import resolve_pvp
    from game.estates import attack_power
    atk = {"melee": 100}
    base = attack_power(atk, set())
    r_raid = resolve_pvp(atk, {}, {"melee": 1}, 0, atk_learned=set(),
                         def_resources={}, atk_power_mult=0.85)
    r_siege = resolve_pvp(atk, {}, {"melee": 1}, 0, atk_learned=set(),
                          def_resources={}, atk_power_mult=1.15)
    assert abs(r_raid["power_a"] - base * 0.85) <= 1, r_raid["power_a"]
    assert abs(r_siege["power_a"] - base * 1.15) <= 1, r_siege["power_a"]
    print(f"8. множители: налёт ×0.85 ({r_raid['power_a']}), осада ×1.15 ({r_siege['power_a']}): OK")

    await reset([va, vb, vc])
    print("\nТЕСТЫ ВИДОВ ПОХОДА ПРОЙДЕНЫ")


asyncio.run(main())
