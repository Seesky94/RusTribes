# -*- coding: utf-8 -*-
"""Уровни зданий: 10 у всех кроме Городища (5), без потолка и лимитов постройки,
бонусы за уровень (найм, патруль, шпионаж, антишпионаж)."""
import asyncio
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import db
import main as m
from game.buildings import (
    BUILDINGS, BUILDING_BY_CODE, cost_for, build_time_sec, extra_bonus_text,
    train_bonus, patrol_radius, spy_speed_mult, antispy_catch_chance, PATROL_RADII,
)

# 1. Все здания кроме Городища имеют ровно 10 уровней, Городище — 5.
for b in BUILDINGS:
    if b.code == "gorodishe":
        assert b.max_level == 5, b
    else:
        assert b.max_level == 10, (b.code, b.max_level)
print("1. уровни: Городище 5, остальные 10: OK")

# 2. Каждый уровень дороже и дольше; потолок открывается Городищем ×2.
for b in BUILDINGS:
    for lvl in range(2, b.max_level + 1):
        prev, cur = cost_for(b, lvl - 1), cost_for(b, lvl)
        for r, v in cur.items():
            assert v >= prev.get(r, 0), (b.code, lvl, r)
        assert build_time_sec(b, lvl - 1) < build_time_sec(b, lvl), (b.code, lvl)
assert patrol_radius(5) == 30 and patrol_radius(10) == 100, PATROL_RADII
assert len(PATROL_RADII) == 10
print("2. рост стоимости/времени и радиус патруля до 100: OK")

# 3. Бонусы зданий без добычи видимы в карточке. Список, а не строка:
# у здания бывает и добыча, и усиление к ней (Мельница, Избы).
for code, expected in [
    ("dvor_druzhiny", "найм Пехота на 30% быстрее"),
    ("scout_guild", "патруль радиусом 100 клеток"),
    ("spy_guild", "шпионаж на 50% быстрее"),
    ("antispy_guild", "чужие доклады о городе грубее на +40%"),
    ("antispy_guild", "чужих лазутчиков ловят с шансом 40%"),
]:
    b = BUILDING_BY_CODE[code]
    assert expected in extra_bonus_text(b, 10), (code, extra_bonus_text(b, 10))
assert extra_bonus_text(BUILDING_BY_CODE["dvor_drovoseka"], 3) is None  # добыча — свой текст
# Тайная служба переработана: теперь она не только ловит, но и дезинформирует.
# Чем выше уровень — тем грубее чужие доклады о городе (см. game/intel.py).
from game import intel
assert intel.antispy_extra_pct(1) == 4 and intel.antispy_extra_pct(10) == 40
print("3. описания бонусов на 10 уровне: OK")

# 4. Найм ускоряется своим зданием; чужой род не получает бонуса.
levels = {"dvor_druzhiny": {"level": 10}}
assert train_bonus(levels, "melee") == 0.7, train_bonus(levels, "melee")  # 1 − 10×3%
assert train_bonus(levels, "cavalry") == 1.0
assert train_bonus({}, "melee") == 1.0
print("4. найм: -3%/ур. своего здания, чужой род без скидки: OK")

# 5. Шпионаж и антишпионаж: шкалы бонусов.
assert spy_speed_mult(0) == 1.0 and spy_speed_mult(10) == 0.5
assert antispy_catch_chance(0) == 0.0 and antispy_catch_chance(10) == 0.4
print("5. шкалы шпионажа и ловли лазутчиков: OK")


class Msg:
    def __init__(self, vk_id, text):
        self.from_id = str(vk_id)
        self.text = text
        self.answers = []

    async def answer(self, text, **kwargs):
        self.answers.append(text)


async def send(vk, text):
    msg = Msg(vk, text)
    await m.route_message(msg)
    return " ".join(msg.answers)


async def behavioral():
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_buildings.db")
    await db.init_db()
    vk = 999501
    await db.create_player(vk, "Тест", "polyane")
    await db.set_coords(vk, 40, 40)
    await db.save_resources(vk, {"gold": 10 ** 7, "wood": 10 ** 7, "grain": 10 ** 7,
                                 "stone": 10 ** 7, "iron": 10 ** 7, "silver": 100})

    # Лимитов постройки больше нет: третий уровень строится без Городища 2.
    out = await send(vk, "строить dvor_drovoseka")
    assert "строится до ур. 1" in out, out
    await db.start_construction(vk, "dvor_drovoseka", 1, int(__import__("time").time()) - 1)
    await db.finish_constructions(vk, int(__import__("time").time()))
    out = await send(vk, "строить dvor_drovoseka")
    assert "строится до ур. 2" in out, out
    await db.start_construction(vk, "dvor_drovoseka", 2, int(__import__("time").time()) - 1)
    await db.finish_constructions(vk, int(__import__("time").time()))
    out = await send(vk, "строить dvor_drovoseka")
    assert "строится до ур. 3" in out, out
    await db.start_construction(vk, "dvor_drovoseka", 3, int(__import__("time").time()) - 1)
    await db.finish_constructions(vk, int(__import__("time").time()))
    # Городище не мешает дальнейшему росту — сразу 4-й уровень.
    out = await send(vk, "строить dvor_drovoseka")
    assert "строится до ур. 4" in out, out
    print("7. и 4-й уровень тоже: потолков больше нет: OK")

    # Карточка здания показывает бонус (военный двор).
    out = await send(vk, "строительство")
    out = await send(vk, "4")  # Военные
    out = await send(vk, "1")  # Дружинный двор
    assert "найм Пехота на 3% быстрее" in out, out
    print("8. бонус военного двора виден в карточке: OK")

    # Шпионаж: Гильдия лазутчиков ускоряет; доклад приходит через spy_sweeper.
    await db.start_construction(vk, "spy_guild", 1, int(__import__("time").time()) - 1)
    await db.finish_constructions(vk, int(__import__("time").time()))
    await db.create_player(999502, "Цель", "slovene")
    await db.set_coords(999502, 41, 41)
    out = await send(vk, "шпионаж 41 41")
    assert "Лазутчики отправлены" in out, out
    spy = await db.get_spy_mission(vk)
    assert spy is not None and spy["x"] == 41 and spy["y"] == 41
    due = await db.finish_spy_missions_due(int(__import__("time").time()) + 10 ** 6)
    assert due and due[0][0] == vk
    print("9. шпионаж: миссия создаётся и завершается: OK")

    await db.save_resources(vk, {"gold": 0, "wood": 0, "grain": 0, "stone": 0, "iron": 0})
    print("\nТЕСТ УРОВНЕЙ ЗДАНИЙ ПРОЙДЕН")


asyncio.run(behavioral())
