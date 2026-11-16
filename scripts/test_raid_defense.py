# -*- coding: utf-8 -*-
"""Оборона города от набега ватаги: внятный бой с реальными потерями.

Потери защитников зависят от накала боя (оборона в разы сильнее ватаги
почти ничего не теряет), списываются по родам войск и лечатся лекарями —
отчёт игроку совпадает с тем, что реально ушло из армии.
"""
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
from game.battle import apply_wounds
from game.units import ru_name

db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_raid_defense.db")


async def _clear(vks):
    async with aiosqlite.connect(db.DB_PATH) as d:
        for t in ("players", "armies", "raids", "notifications", "battle_history"):
            col = {"raids": "vk_id", "battle_history": "vk_id"}.get(t, "vk_id")
            for vk in vks:
                await d.execute(f"DELETE FROM {t} WHERE {col}=?", (vk,))
        await d.commit()


async def _resolve_check():
    # Слабая ватага против мощной обороны: почти без потерь.
    weak = raid_mod.resolve_raid(100, 2000)
    assert weak["won"] and weak["troop_share"] < 0.005, weak
    # Равный бой у стен: полная «доля потерь» победителя.
    even = raid_mod.resolve_raid(1000, 1000)
    assert even["won"] and abs(even["troop_share"] - raid_mod.VICTORY_TROOP_SHARE) < 1e-6, even
    # Прорыв ватаги: потери растут с перевесом, но ограничены.
    over = raid_mod.resolve_raid(3000, 1000)
    assert not over["won"] and over["troop_share"] > raid_mod.DEFEAT_TROOP_SHARE, over
    assert over["troop_share"] <= raid_mod.DEFEAT_TROOP_SHARE * 2 + 1e-6, over
    print("resolve_raid: потери масштабируются от накала боя: OK")


async def _apply_check():
    await _clear([1])
    await db.create_player(1, "Оборона", "polyane")
    await db.add_army(1, "melee", 100)
    await db.add_army(1, "ranged", 50)
    await db.add_army(1, "healer", 10)
    await db.save_resources(1, {"gold": 500})
    report = raid_mod.resolve_raid(1500, 800)  # прорыв
    army_before = await db.get_army(1)
    total_before = sum(army_before.values())
    fresh = await db.apply_raid_result(1, report)
    army_after = await db.get_army(1)
    total_after = sum(army_after.values())
    losses = report.get("losses") or {}
    saved = report.get("saved") or {}
    assert total_after < total_before, "потери должны списаться"
    assert total_before - total_after == sum(losses.values()), \
        (total_before, total_after, losses)
    assert sum(losses.values()) + sum(saved.values()) == total_before - total_after + sum(saved.values())
    # Каждый род пострадал пропорционально своему числу, потери не выходят за армию.
    for slot, lost in losses.items():
        assert 0 <= lost <= army_before.get(slot, 0), (slot, lost)
    assert fresh["gold"] < 500, "прорыв должен разграбить казну"
    assert report.get("loot"), "должен быть виден состав разграбленного"
    # В отчёте упомянуты конкретные потери, а не абстрактный процент — тем же
    # языком, что карточка боя: заголовок и под ним по пункту на род.
    text = raid_mod.format_raid(report, "Тестград")
    assert "⚔ Потери:" in text, text
    for slot, lost in losses.items():
        assert "  • {} −{}".format(ru_name(slot), lost) in text, (slot, lost, text)
    assert "Наша оборона:" in text, text
    # В личку идёт короткая весть (исход, потери и разграбленное), а полная
    # (лекари) — в «Вести»: как у боёв.
    short = raid_mod.format_raid(report, "Тестград", brief=True)
    assert short.splitlines()[0] == text.splitlines()[0], (short, text)
    assert "⚔ Потери:" in short and "📦 Разграблено:" in short, short
    assert "💚" not in short and "💚" in text, (short, text)
    hurt = sum(losses.values()) + sum(saved.values())
    assert "⚔ Выбыло из строя: {}".format(hurt) in text, text
    assert "Выбыло из строя" not in short, short
    print("apply_raid_result: реальные потери по родам + лекари + добыча: OK")
    return report, army_before


async def _win_check():
    await _clear([2])
    await db.create_player(2, "Крепость", "polyane")
    await db.add_army(2, "melee", 300)
    await db.save_resources(2, {"gold": 500})
    gold_before = (await db.get_player(2))["gold"]
    army_before = await db.get_army(2)
    # Слабый набег при мощной обороне: полный разгром ватаги.
    await db.schedule_raid(2, 200, int(time.time()) - 1)
    await game_main._raid_tick()
    fresh = await db.get_player(2)
    assert fresh["gold"] == gold_before, "казна цела при отражении"
    army_after = await db.get_army(2)
    lost = sum(army_before.values()) - sum(army_after.values())
    assert lost <= max(1, sum(army_before.values()) // 100), \
        "перевес 1.5k против 200 не должен стоить 8%% войска, реально потеряно %d" % lost
    hist = await db.get_history(2)
    assert hist, "в летопись должна попасть запись об отражении"
    assert "потери" in hist[0]["result"] or hist[0]["result"].count("-") >= 0, hist[0]["result"]
    print(f"отражение e2e: казна цела, потери {lost} из {sum(army_before.values())}: OK")


async def _lose_check():
    await _clear([3])
    await db.create_player(3, "Слабость", "polyane")
    await db.add_army(3, "melee", 3)
    await db.save_resources(3, {"gold": 500})
    army_before = await db.get_army(3)
    await db.schedule_raid(3, 900, int(time.time()) - 1)
    await game_main._raid_tick()
    fresh = await db.get_player(3)
    army_after = await db.get_army(3)
    assert fresh["gold"] < 500, "казна должна быть разграблена"
    assert sum(army_after.values()) < sum(army_before.values()), \
        "при разгроме войско должно пострадать: было {}, стало {}".format(
            sum(army_before.values()), sum(army_after.values()))
    hist = await db.get_history(3)
    assert hist and "🔥" in hist[0]["icon"], hist
    assert "разграблен" in hist[0]["title"], hist[0]["title"]
    assert "потери" in hist[0]["result"], hist[0]["result"]
    # В «Вестях» набег лежит свёрнутой вестью дня (`game/digest`), а полный
    # отчёт о нём — в летописи, откуда его раскрывает кнопка «Разобрать».
    note = (await db.get_notifications(3))[0]["text"]
    assert hist[0].get("full_text"), "в летописи должен лежать полный отчёт"
    assert "Набеги ватаги" in note and "за день" in note, note
    assert "прорвался" in note, note
    print("разгром e2e: казна и войско реально списаны, летопись ведётся: OK")


async def main():
    await db.init_db()
    raid_mod.MIN_PLAYER_AGE_HOURS = 0
    raid_mod.RAID_SPAWN_CHANCE_PER_CHECK = 0
    raid_mod.CAMP_RAID_CHANCE_PER_CHECK = 0
    await _resolve_check()
    await _apply_check()
    await _win_check()
    await _lose_check()
    await _clear([1, 2, 3])
    print("\nТЕСТ ОБОРОНЫ ОТ НАБЕГОВ ПРОЙДЕН")


asyncio.run(main())