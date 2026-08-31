"""Набеги диких ватаг: raid_sweeper назначает набеги и разрешает созревшие."""
import asyncio
import os
import random
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import aiosqlite

import db
import main as game_main
from game import raids as raid_mod

db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_raid_sweeper.db")


async def _pending_raids(vk_id):
    async with aiosqlite.connect(db.DB_PATH) as d:
        d.row_factory = aiosqlite.Row
        cur = await d.execute("SELECT power, arrive_at, x, y FROM raids WHERE vk_id=?", (vk_id,))
        return [dict(r) for r in await cur.fetchall()]


async def reset(vks):
    async with aiosqlite.connect(db.DB_PATH) as d:
        for t in ("players", "buildings", "armies", "sciences", "transfers",
                  "scouts", "patrols", "spies", "trainings", "researches",
                  "expeditions", "marches", "garrisons", "estates", "raid_log",
                  "market_orders", "raids", "notifications", "buffs"):
            col = {"market_orders": "seller_vk_id", "transfers": "vk_from",
                   "garrisons": "owner_vk_id"}.get(t, "vk_id")
            for vk in vks:
                await d.execute(f"DELETE FROM {t} WHERE {col}=?", (vk,))
        await d.execute("DELETE FROM camps")
        await d.commit()


async def main():
    await db.init_db()
    va, vb, vc = 999061, 999062, 999063
    raid_mod.MIN_PLAYER_AGE_HOURS = 0
    # Этот тест про разрешение набегов: спавн лагерей отключаем (он покрыт
    # отдельным test_camp_raids), чтобы _raid_tick был детерминированным.
    raid_mod.RAID_SPAWN_CHANCE_PER_CHECK = 0
    raid_mod.CAMP_RAID_CHANCE_PER_CHECK = 0
    await reset([va, vb, vc])

    # --- 0. Калибровка силы ватаги под шкалу обороны ---
    for L in (5, 20, 50, 80):
        lo = 10 + 8 * L
        hi = 30 + 14 * L
        assert 0 < lo <= hi, (L, lo, hi)
        # Гарнизон 1.5 мечника на уровень зданий отбивает даже худший набег.
        garrison = max(1, int(L * 1.5 + 0.999))
        guard = raid_mod.defense_power({"melee": garrison}, 0)
        assert guard >= hi, (L, guard, hi)
        # Половина такого гарнизона — ещё не гарантия: набег может пройти.
        half = raid_mod.defense_power({"melee": max(1, garrison // 2)}, 0)
        assert half < hi, (L, half, hi)
    print("0. калибровка: гарнизон 1.5 мечника/ур. отбивает ватагу, половина — нет: OK")

    # --- 1. Ватага из лагеря (30,30) бьёт город в радиусе ---
    await db.create_player(va, "Селянин", "polyane")
    await db.set_coords(va, 30, 30)
    await db.create_player(vb, "Дальний", "polyane")
    await db.set_coords(vb, 100, 100)
    await db.add_army(va, "melee", 50)
    raid = await game_main._camp_raid(30, 30, int(time.time()))
    assert raid is not None and raid[0] == va, raid
    await db.schedule_raid(*raid)
    scheduled = await _pending_raids(va)
    assert scheduled and scheduled[0]["x"] == 30 and scheduled[0]["y"] == 30, scheduled
    assert scheduled[0]["arrive_at"] > int(time.time()), "путь от лагеря занимает время"
    assert not await _pending_raids(vb), "дальний город (100,100) вне радиуса"
    print(f"1. лагерь (30,30) → набег на город в радиусе, дальний (100,100) в безопасности: OK")

    # --- 2. Оберег мира защищает от набегов ---
    await reset([va, vb, vc])
    await db.create_player(vb, "Мирный", "polyane")
    await db.set_coords(vb, 31, 31)
    await db.set_buff(vb, "shield", int(time.time()) + 3600)
    raid = await game_main._camp_raid(31, 31, int(time.time()))
    assert raid is None, "под оберегом ватаги не выбирают город"
    print("2. оберег мира: ватаги обходят стороной: OK")

    # --- 3. Разрешение: слабая оборона -> грабёж и потери ---
    await reset([va, vb])
    await db.create_player(va, "Селянин", "polyane")
    await db.set_coords(va, 30, 30)
    await db.add_army(va, "melee", 2)  # слишком слабо против ватаги
    await db.save_resources(va, {"gold": 500, "wood": 500, "grain": 500,
                                 "stone": 500, "iron": 500})
    await db.schedule_raid(va, 500, int(time.time()) - 1)  # ватага уже у стен
    gold_before = (await db.get_player(va))["gold"]
    army_before = await db.get_army(va)
    await game_main._raid_tick()
    fresh = await db.get_player(va)
    army_after = await db.get_army(va)
    assert fresh["gold"] < gold_before, "при провале обороны казна должна пострадать"
    assert sum(army_after.values()) <= sum(army_before.values()), "ватага должна нанести потери"
    assert (await db.pop_due_raids(int(time.time()))) == [], "созревший набег должен быть снят"
    print(f"3. разграбление: казна {gold_before} → {fresh['gold']}, войско "
          f"{sum(army_before.values())} → {sum(army_after.values())}: OK")

    # --- 4a. «Текущие дела» показывают идущую ватагу с таймером ---
    await reset([va, vb])
    await db.create_player(va, "Селянин", "polyane")
    await db.set_coords(va, 30, 30)
    await db.schedule_raid(va, 400, int(time.time()) + 600, 30, 30)

    class Msg:
        def __init__(self, vk_id):
            self.from_id = str(vk_id)
            self.answers = []

        async def answer(self, text, **kwargs):
            self.answers.append(text)

    await db.spawn_camp(35, 35, 400)
    await db.spawn_camp(70, 70, 700)
    p = await db.get_player(va)
    m = Msg(va)
    await game_main.send_tasks_menu(m, dict(p))
    text = " ".join(m.answers)
    # ETA в минутах (на границе секунд может быть «9 мин 59 с» — не цепляемся за точное число).
    assert "🔥 Ватага из (30,30) движется к городу" in text and "мин" in text, text
    assert "400" not in text, "сила ватаги не раскрывается заранее: " + text
    assert "🔥 Лагерь ватаги (35, 35)" in text, text
    assert "🔥 Лагерь ватаги (70, 70)" not in text, text
    assert "радиусе 30" in text, text
    print("4a. текущие дела показывают ближайший лагерь с координатами и радиусом: OK")

    # --- 4. Крепкая оборона отбивает ватагу ---
    await reset([va, vb, vc])
    await db.create_player(va, "Селянин", "polyane")
    await db.set_coords(va, 30, 30)
    await db.add_army(va, "melee", 300)
    await db.save_resources(va, {"gold": 500, "wood": 500, "grain": 500,
                                 "stone": 500, "iron": 500})
    await db.schedule_raid(va, 200, int(time.time()) - 1)
    gold_before = (await db.get_player(va))["gold"]
    await game_main._raid_tick()
    fresh = await db.get_player(va)
    assert fresh["gold"] == gold_before, "при отражении набега казна не страдает"
    print(f"4. отражение: оборона сильнее ватаги, казна цела ({fresh['gold']}): OK")

    await reset([va, vb, vc])
    print("\nТЕСТ НАБЕГОВ ВАТАГ ПРОЙДЕН")


asyncio.run(main())
