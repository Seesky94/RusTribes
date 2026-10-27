# -*- coding: utf-8 -*-
"""🏛 Учёный двор: указы за очки науки.

Что стережёт эта проверка:
1. список указов: шесть штук, у каждого цена в очках, срок и название;
2. покупка — одна заявка: очки уходят ровно один раз, второй указ поверх
   первого не берётся, тот же указ продлевается, потолок суток держится,
   нехватка очков ничего не списывает;
3. истёкший указ не мешает взять новый;
4. экран называет цену, остаток срока и исход покупки;
5. указы входят в игру: скорость марша, срок стройки, добыча, оборона,
   удар рати и разброс чужих докладов;
6. кнопка «🏛 Учёный двор» и цифры на экране ведут туда, куда обещают.
"""

import asyncio
import inspect
import os
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import aiosqlite

import db
from game import decrees, tick
from game.buildings import BUILDING_BY_CODE, build_time_sec
from game.intel import intel_spread

db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_academy.db")

ROOT = Path(__file__).resolve().parent.parent


class Msg:
    def __init__(self):
        self.answers = []

    async def answer(self, text, keyboard=None):
        self.answers.append(text)

    @property
    def text(self):
        return "\n".join(self.answers)


async def reset(vk):
    async with aiosqlite.connect(db.DB_PATH) as d:
        for t in ("players", "buildings", "armies", "buffs", "sciences"):
            await d.execute(f"DELETE FROM {t} WHERE vk_id=?", (vk,))
        await d.commit()


async def grant(vk, points):
    await db.execute_update(
        "UPDATE players SET science_points = ? WHERE vk_id = ?", (points, vk))


async def main():
    await db.init_db()

    # 1. Список указов.
    assert len(decrees.DECREES) == 6, len(decrees.DECREES)
    codes = [d.code for d in decrees.DECREES]
    assert len(set(codes)) == 6, codes
    for d in decrees.DECREES:
        assert d.sp > 0 and d.hours > 0 and d.title and d.desc, d
        assert decrees.buff_code(d.code) == "decree:" + d.code
    # Разбор названия: команда «указ …» понимает и короткое слово, и полное имя.
    assert decrees.resolve_decree("гонцы").code == "goncy"
    assert decrees.resolve_decree("указ о стройке").code == "stroyka"
    assert decrees.resolve_decree("стройка").code == "stroyka"
    assert decrees.resolve_decree("оброк").code == "chistyy_obrok"
    assert decrees.resolve_decree("нет такого") is None
    print("1. шесть указов, названия разбираются: OK")

    vk = 999501
    await reset(vk)
    await db.create_player(vk, "Тест", "polyane")
    await grant(vk, 100)

    # 2. Покупка: очки уходят один раз, срок ложится впрок.
    now = int(time.time())
    res = await db.buy_decree(vk, "goncy", 25, 6, now, max_hours=decrees.DECREE_MAX_HOURS)
    assert res == "ok", res
    p = await db.get_player(vk)
    assert round(p["science_points"], 1) == 75, p["science_points"]
    until = await decrees.until_of(vk, "goncy")
    assert abs(until - (now + 6 * 3600)) <= 5, until
    print("2. указ куплен за 25 очков и держится 6 часов: OK")

    # Второй указ поверх первого не берут — и очки не трогают.
    res = await db.buy_decree(vk, "zaseka", 35, 6, now, max_hours=decrees.DECREE_MAX_HOURS)
    assert res == "busy", res
    p = await db.get_player(vk)
    assert round(p["science_points"], 1) == 75, p["science_points"]
    assert await decrees.until_of(vk, "zaseka") is None
    print("3. второй указ разом не берётся, очки на месте: OK")

    # Тот же указ можно взять впрок: срок ложится к действующему.
    res = await db.buy_decree(vk, "goncy", 25, 6, now, max_hours=decrees.DECREE_MAX_HOURS)
    assert res == "ok", res
    until = await decrees.until_of(vk, "goncy")
    assert abs(until - (now + 12 * 3600)) <= 5, until
    p = await db.get_player(vk)
    assert round(p["science_points"], 1) == 50, p["science_points"]
    print("4. тот же указ продлён до 12 часов: OK")

    # Потолок — сутки: четвёртый срок упирается в него, а не перелезает.
    await grant(vk, 200)
    for _ in range(2):
        res = await db.buy_decree(vk, "goncy", 25, 6, now,
                                  max_hours=decrees.DECREE_MAX_HOURS)
        assert res == "ok", res
    assert abs(await decrees.until_of(vk, "goncy") - (now + 24 * 3600)) <= 5
    before = round((await db.get_player(vk))["science_points"], 1)
    res = await db.buy_decree(vk, "goncy", 25, 6, now, max_hours=decrees.DECREE_MAX_HOURS)
    assert res == "full", res
    after = round((await db.get_player(vk))["science_points"], 1)
    assert before == after, (before, after)
    print("5. впрок — ровно сутки, дальше «полно» и очки целы: OK")

    # 3в. Истёкший указ нового не держит.
    await db.execute_update(
        "UPDATE buffs SET until = ? WHERE vk_id = ? AND code = ?",
        (now - 60, vk, decrees.buff_code("goncy")))
    res = await db.buy_decree(vk, "zaseka", 35, 6, now, max_hours=decrees.DECREE_MAX_HOURS)
    assert res == "ok", res
    print("6. истёкший указ не мешает новому: OK")

    # 3г. Нехватка очков: указ не встаёт, очки не уходят.
    vk2 = 999502
    await reset(vk2)
    await db.create_player(vk2, "Бедняк", "polyane")
    await grant(vk2, 10)
    res = await db.buy_decree(vk2, "goncy", 25, 6, int(time.time()),
                              max_hours=decrees.DECREE_MAX_HOURS)
    assert res == "poor", res
    assert round((await db.get_player(vk2))["science_points"], 1) == 10
    assert await decrees.until_of(vk2, "goncy") is None
    print("7. нехватка очков: отказ без списания: OK")

    # 4. Экран: цены, срок, исход покупки.
    import screens.academy as academy

    m = Msg()
    await academy.send_academy(m, dict(await db.get_player(vk2)))
    text = m.text
    for d in decrees.DECREES:
        assert d.title in text, (d.title, text)
        assert str(d.sp) in text, (d.sp, text)
    assert (await db.get_player(vk2))["menu"] == "academy"
    print("8. экран называет все указы с ценой и ставит состояние «academy»: OK")

    m = Msg()
    await academy.try_buy_decree(m, dict(await db.get_player(vk2)), decrees.DECREE_BY_CODE["goncy"])
    assert "Не хватает очков науки: 25 (у тебя 10)." in m.text, m.text
    await grant(vk2, 100)
    m = Msg()
    await academy.try_buy_decree(m, dict(await db.get_player(vk2)), "goncy")
    assert "🏛 Указ «Гонцы»" in m.text and "Держится ещё" in m.text, m.text
    # Занятый указ назван по имени.
    m = Msg()
    await academy.try_buy_decree(m, dict(await db.get_player(vk2)), "zaseka")
    assert "Уже держится указ «Гонцы»" in m.text, m.text
    # Запас впрок на пределе — «взят впрок», без списания.
    await db.execute_update(
        "UPDATE buffs SET until = ? WHERE vk_id = ? AND code = ?",
        (int(time.time()) + 24 * 3600, vk2, decrees.buff_code("goncy")))
    before = round((await db.get_player(vk2))["science_points"], 1)
    m = Msg()
    await academy.try_buy_decree(m, dict(await db.get_player(vk2)), "goncy")
    assert "взят впрок" in m.text, m.text
    assert round((await db.get_player(vk2))["science_points"], 1) == before
    print("9. экран отвечает на отказ, успех и предел запаса: OK")

    # 5. Эффекты.
    from game import march as march_mod
    base_speed = await march_mod.speed_mult(vk2)
    assert abs(base_speed - decrees.MARCH_SPEED) < 1e-9, base_speed
    await db.execute_update("DELETE FROM buffs WHERE vk_id = ?", (vk2,))
    assert abs(await march_mod.speed_mult(vk2) - 1.0) < 1e-9
    print("10. «Гонцы» ускоряют марш и разведку, без указа скорость прежняя: OK")

    import screens.construction as construction
    izba = BUILDING_BY_CODE["izby"]
    plain_sec = build_time_sec(izba, 2)
    assert await construction.build_seconds(dict(await db.get_player(vk2)), izba, 2) == plain_sec
    await db.buy_decree(vk2, "stroyka", 35, 12, int(time.time()),
                        max_hours=decrees.DECREE_MAX_HOURS)
    fast_sec = await construction.build_seconds(dict(await db.get_player(vk2)), izba, 2)
    assert fast_sec == max(1, round(plain_sec * decrees.BUILD_SPEED)), (plain_sec, fast_sec)
    print("11. «Указ о стройке» сокращает срок на четверть: OK")

    assert abs(decrees.prod_mult({"chistyy_obrok"}) - 1.15) < 1e-9
    assert abs(decrees.attack_mult({"ratnyy_ustav"}) - 1.15) < 1e-9
    assert abs(decrees.defense_mult({"zaseka"}) - 1.20) < 1e-9
    assert decrees.prod_mult(set()) == 1.0 and decrees.attack_mult(set()) == 1.0
    print("12. множители добычи, удара и обороны: OK")

    # Добыча: то же число, что видит профиль, растёт ровно на 15%.
    levels = await db.get_levels(vk2)
    plain = tick.production_per_hour(levels, "polyane", set())
    boosted = tick.production_per_hour(levels, "polyane", set(),
                                       decree_mult=decrees.prod_mult({"chistyy_obrok"}))
    assert plain, "у города нет ни одного прихода — проверять нечего"
    for res, value in plain.items():
        if value:
            assert abs(boosted[res] - round(value * 1.15, 1)) < 0.15, (res, plain, boosted)
    print("13. «Чистый оброк» поднимает почасовой приход на 15%: OK")

    # Доклад о цели: «Скрытый ход» делает чужие доклады грубее.
    quiet = intel_spread(3, (), 0, ())
    muddy = intel_spread(3, (), 0, (), ("skrytyy_hod",))
    assert muddy > quiet, (quiet, muddy)
    # И с наукой «Ложный след» складывается, а не подменяет её.
    both = intel_spread(3, (), 0, ("lozhny_sled",), ("skrytyy_hod",))
    assert both > intel_spread(3, (), 0, ("lozhny_sled",)), both
    await db.execute_update("DELETE FROM buffs WHERE vk_id = ?", (vk2,))
    await db.buy_decree(vk2, "skrytyy_hod", 30, 12, int(time.time()),
                        max_hours=decrees.DECREE_MAX_HOURS)
    from game.intel import spread_of, target_deception
    target = await target_deception(vk2)
    assert "skrytyy_hod" in target["decrees"], target
    assert spread_of({}, target) > spread_of({}, {"sciences": set()})
    print("14. «Скрытый ход» входит в доклады разведки: OK")

    # Проводка в бой и тик: числа идут в те же места, что у знамён.
    resolve_src = (ROOT / "game" / "resolve.py").read_text(encoding="utf-8")
    assert "_decrees.attack_mult(atk_decrees)" in resolve_src, "удар не усилен указом"
    assert "def_power_mult=_decrees.defense_mult(def_decrees)" in resolve_src
    assert "def_power_mult=_decrees.defense_mult(await _decrees.active(target[\"vk_id\"]))" \
        in resolve_src, "сбор не видит «Засеку» защитника"
    assert "_decrees.attack_mult(await _decrees.active(march[\"vk_id\"]))" in resolve_src, \
        "бой с лагерем не видит «Ратного устава»"
    sweep_src = (ROOT / "game" / "sweepers.py").read_text(encoding="utf-8")
    assert "defense *= _decrees.defense_mult(await _decrees.active(vk_id))" in sweep_src
    raids_src = (ROOT / "game" / "raids.py").read_text(encoding="utf-8")
    assert "p *= decree_def" in raids_src, "карточка обороны не видит «Засеку»"
    tick_src = (ROOT / "game" / "tick.py").read_text(encoding="utf-8")
    assert "_decrees.prod_mult(await _decrees.active(vk_id))" in tick_src
    print("15. «Ратный устав», «Засека» и «Чистый оброк» добрались до боя и тика: OK")

    # 6. Кнопка и цифры.
    from screens.commands import norm
    assert norm("🏛 Учёный двор") == "учёный двор", norm("🏛 Учёный двор")
    router_src = (ROOT / "screens" / "router.py").read_text(encoding="utf-8")
    assert 'if command in ("учёный двор"' in router_src
    assert "await send_academy(message, player)" in router_src
    assert router_src.count('menu == "academy"') == 2, router_src.count('menu == "academy"')
    assert "await try_buy_decree(message, player, DECREES[n - 1])" in router_src
    assert "await send_science_menu(message, player)" in router_src
    science_src = (ROOT / "screens" / "science.py").read_text(encoding="utf-8")
    assert 'Text("🏛 Учёный двор")' in science_src
    commands_src = (ROOT / "screens" / "commands.py").read_text(encoding="utf-8")
    assert "«учёный двор»" in commands_src and "«указ гонцы»" in commands_src
    print("16. кнопка, цифры и «Назад» ведут в Учёный двор: OK")

    # Экран не молчит про действующий указ: в списке виден остаток срока.
    m = Msg()
    await academy.send_academy(m, dict(await db.get_player(vk2)))
    assert "держится ещё" in m.text, m.text
    print("17. в списке видно, сколько ещё держится указ: OK")

    # Новый модуль не тянет за собой экраны: game/ остаётся без UI.
    src = inspect.getsource(decrees)
    assert "screens" not in src and "vkbottle" not in src
    print("\nУЧЁНЫЙ ДВОР ПРОВЕРЕН")


asyncio.run(main())
