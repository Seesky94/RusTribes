# -*- coding: utf-8 -*-
"""Новые науки (20.09): каждая — в свою дыру, и каждая что-то делает.

Проверки идут от списка наук к их работе: «Урочное дело» режет жалование,
«Обозное дело» добавляет вместимости, «Таранное дело» меняет бой у стены,
«Набат» расширяет дозор, «Ложный след» путает чужие
доклады, «Двойной агент» называет хозяина лазутчиков, «Мыто» берёт десятину
с чужого обоза на своей дороге, «Гостиный двор» уменьшает потерю на сбыте,
а «Витяжий устав» сокращает ранение и выкуп витязя.

Заодно стережётся переименование: «Осадное дело» стало «Мародерством», но код
(`osadnoe`) остался прежним — иначе уже изученное пропало бы у игроков.
"""
import asyncio
import os
import random
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import aiosqlite

import db

NEW = {
    "taran": "Таранное дело",
    "oboznoe": "Обозное дело",
    "vityazhiy": "Витяжий устав",
    "nabat": "Набат",
    "lozhny_sled": "Ложный след",
    "dvoynoy_agent": "Двойной агент",
    "urochnoe": "Урочное дело",
    "myto": "Мыто",
    "gostiny": "Гостиный двор",
}


async def set_level(vk, code, level):
    """Уровень постройки напрямую — тесты так и делают (см. probe_limits).

    Путь берём из `db.DB_PATH`: у фасада нет `_path`, и переменную окружения
    `RPG_DB_PATH` раннер подменяет каждому тесту своей копией базы.
    """
    async with aiosqlite.connect(db.DB_PATH) as con:
        await con.execute(
            "INSERT OR REPLACE INTO buildings (vk_id, code, level, target_level, ready_at)"
            " VALUES (?, ?, ?, NULL, NULL)", (vk, code, level))
        await con.commit()


def test_sciences_are_listed():
    """Все девять — в списке, с названием и делом; «Осадное дело» переименовано."""
    from game.sciences import SCIENCE_BY_CODE, SCIENCE_GROUPS

    groups = {code for code, _ in SCIENCE_GROUPS}
    for code, title in NEW.items():
        sci = SCIENCE_BY_CODE.get(code)
        assert sci is not None, code
        assert sci.title == title, (code, sci.title)
        assert sci.effect and sci.sp > 0 and sci.sec > 0, (code, sci.effect)
        assert sci.group in groups, (code, sci.group)
    osad = SCIENCE_BY_CODE["osadnoe"]
    assert osad.title == "Мародерство", osad.title
    assert "грабеж" in osad.effect.lower(), osad.effect
    print("  девять наук на месте, «Осадное дело» стало «Мародерством» — OK")


def test_all_sciences_have_effect_reader():
    """У каждой новой науки есть свой множитель, и без неё он равен единице."""
    from game import sciences as S

    readers = {
        "oboznoe": S.carry_multiplier,
        "urochnoe": S.upkeep_multiplier,
        "taran": S.ram_skill_multiplier,
        "nabat": S.recon_multiplier,
        "lozhny_sled": S.deception_multiplier,
        "vityazhiy": S.wound_multiplier,
        "gostiny": S.sell_loss_refund,
    }
    for code, reader in readers.items():
        base = reader(set())
        assert base in (1.0, 0.0), (code, base)
        assert reader({code}) != base, code
    assert S.ransom_multiplier({"vityazhiy"}) < 1.0
    print("  у каждой науки свой множитель, без неё — ровно ничего — OK")


def test_upkeep_science_cuts_salary():
    """«Урочное дело»: жалование −15%, и ни рублём меньше."""
    from game.tick import upkeep_per_hour

    army = {"melee": 100, "cavalry": 50, "caster": 10}
    plain = upkeep_per_hour(army)
    learned = upkeep_per_hour(army, {"urochnoe"})
    for res, value in plain.items():
        assert learned[res] < value, (res, value, learned[res])
        assert abs(learned[res] - round(value * 0.85, 2)) <= 0.02, (res, value, learned[res])
    print("  «Урочное дело» платит 85% жалования — OK")


def test_carry_science_adds_capacity():
    """«Обозное дело»: вместимость рати +25%."""
    from game.units import army_carry

    army = {"carrier": 100, "melee": 200, "flying": 50}
    plain = army_carry(army)
    assert army_carry(army, learned={"oboznoe"}) == int(plain * 1.25), plain
    # Витязи и знамёна множатся вместе с наукой, а не вместо неё.
    assert army_carry(army, 1.2, {"oboznoe"}) == int(plain * 1.2 * 1.25)
    print("  «Обозное дело» добавляет четверть вместимости — OK")


def test_ram_science_hits_harder():
    """«Таранное дело»: та же рать сносит со стены больше.

    Стена — десятого уровня и остаётся целой: если пролом всё равно случится,
    счёт «снятого со стены» выходит одинаковым и разницы не показывает.
    """
    from game.battle import resolve_pvp, split_army

    mirror = {"melee": 500, "ranged": 200, "cavalry": 200, "flying": 60,
              "carrier": 120, "healer": 20, "caster": 10}
    atk = {code: int(n * 1.6) for code, n in mirror.items()}

    def saps(learned):
        total = 0.0
        for seed in range(10):
            random.seed(seed)
            combat, support = split_army(dict(atk))
            report = resolve_pvp(combat, support, dict(mirror), 10, atk_learned=learned,
                                 march_kind="attack", siege_train=True, siege_ram=10)
            wall = report.get("wall") or {}
            total += float(wall.get("hp", 0)) - float(wall.get("hp_left", 0))
        return total

    plain = saps(set())
    skilled = saps({"taran"})
    assert skilled > plain, (plain, skilled)
    print("  «Таранное дело» снимает со стены {:.0f} против {:.0f} — OK".format(skilled, plain))


def test_nabat_widens_the_watch():
    asyncio.run(_nabat())


async def _nabat():
    """«Набат»: дозор города видит чужую рать дальше."""
    from game.meet import _guild_radius

    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_nabat.db")
    await db.init_db()
    vk = 999801
    await db.create_player(vk, "Сторож", "polyane")
    await db.set_coords(vk, 50, 50)
    await set_level(vk, "scout_guild", 5)
    plain = await _guild_radius(vk)
    await db.learn_science(vk, "nabat")
    wide = await _guild_radius(vk)
    assert plain > 0 and wide > plain, (plain, wide)
    print("  «Набат»: дозор {} клеток против {} — OK".format(wide, plain))


def test_false_trail_thickens_reports():
    """«Ложный след»: чужие доклады о тебе грубее — и без Тайной службы тоже."""
    from game.intel import intel_spread

    plain = intel_spread(3, (), 0, ())
    with_trail = intel_spread(3, (), 0, ("lozhny_sled",))
    assert with_trail > plain, (plain, with_trail)
    # Тайная служба и «Ложный след» вместе смущают сильнее, чем служба одна.
    service = intel_spread(3, (), 4, ())
    both = intel_spread(3, (), 4, ("lozhny_sled",))
    assert both > service > plain, (plain, service, both)
    print("  «Ложный след»: доклад ±{:.0f}% против ±{:.0f}% — OK".format(both * 100, plain * 100))


def test_double_agent_names_the_sender():
    asyncio.run(_double_agent())


async def _double_agent():
    """«Двойной агент»: хозяин города узнаёт, чьи лазутчики к нему ходили."""
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_agent.db")
    await db.init_db()
    spy, target = 999802, 999803
    await db.create_player(spy, "Лазутчик", "polyane")
    await db.set_coords(spy, 20, 20)
    await db.create_player(target, "Хозяин", "polyane")
    await db.set_coords(target, 40, 40)
    await db.learn_science(target, "dvoynoy_agent")
    await db.start_spy_mission(spy, 40, 40, int(time.time()) - 5)
    from game.sweepers import spy_sweeper
    task = asyncio.create_task(spy_sweeper())
    await asyncio.sleep(6)
    task.cancel()
    notes = await db.get_notifications(target)
    hit = [n["text"] for n in notes if "Лазутчик" in n["text"] and "разведали" in n["text"]]
    assert hit, notes
    print("  «Двойной агент» назвал «Лазутчика» — OK")


def test_customs_takes_duty_on_the_road():
    """«Мыто»: владелец земли у дороги берёт десятину с чужого обоза."""
    from game import customs

    assert customs.road_passes_land(((10, 10), (10, 40)), [(12, 25)])
    assert not customs.road_passes_land(((10, 10), (10, 40)), [(30, 25)])
    taken, left = customs.split_duty({"gold": 1000, "wood": 10}, 1)
    assert taken == {"gold": 100, "wood": 1}, taken
    assert left == {"gold": 900, "wood": 9}, left
    # Двое хозяев на одной дороге делят пошлину, а не удваивают её.
    taken2, _ = customs.split_duty({"gold": 1000}, 2)
    assert taken2 == {"gold": 100}, taken2
    print("  «Мыто» берёт десятину и делит её на всех хозяев дороги — OK")


def test_customs_pays_on_return():
    asyncio.run(_customs_return())


async def _customs_return():
    """Возвращение с чужой добычей мимо владения с «Мытом» платит пошлину."""
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_customs.db")
    await db.init_db()
    raider, taxman, stranger = 999804, 999805, 999806
    await db.create_player(raider, "Рейдер", "polyane")
    await db.set_coords(raider, 10, 10)
    await db.create_player(taxman, "Таможня", "polyane")
    await db.set_coords(taxman, 12, 25)
    await db.learn_science(taxman, "myto")
    await db.add_estate(taxman, "varnitsa", 1, x=12, y=25)
    # Сосед с наукой, но землёй в стороне: пошлины не берёт.
    await db.create_player(stranger, "Дальний", "polyane")
    await db.set_coords(stranger, 30, 25)
    await db.learn_science(stranger, "myto")
    await db.add_estate(stranger, "varnitsa", 1, x=30, y=25)
    before_tax = (await db.get_player(taxman))["gold"]
    before_raid = (await db.get_player(raider))["gold"]
    from game.sweepers import _process_march
    await _process_march({"id": 1, "vk_id": raider, "x": 10, "y": 40, "army": {},
                          "kind": "return", "loot": {"gold": 1000}})
    tax_after = (await db.get_player(taxman))["gold"]
    raid_after = (await db.get_player(raider))["gold"]
    assert tax_after - before_tax == 100, (before_tax, tax_after)
    assert raid_after - before_raid == 900, (before_raid, raid_after)
    print("  пошлина 100 досталась хозяину земли, рейдер привёз 900 — OK")


def test_market_science_cuts_the_loss():
    """«Гостиный двор»: бросовый сбыт теряет вдвое меньше."""
    from game.market import sell_gain

    plain = sell_gain("wood", 1000)
    with_yard = sell_gain("wood", 1000, {"gostiny"})
    assert with_yard > plain, (plain, with_yard)
    # Полной цены торг не даёт ни с наукой: она живёт на рынке игроков.
    assert with_yard < 1000, with_yard
    print("  «Гостиный двор»: 1000 дерева за {} против {} золота — OK".format(with_yard, plain))


def test_hero_science_wounds_less_and_cheapens():
    asyncio.run(_hero_science())


async def _hero_science():
    """«Витяжий устав»: витязь встаёт быстрее, выкуп дешевле."""
    from game.heroes import HEROES, ransom_fast, wound_seconds

    plain_s, fast_s = wound_seconds(), ransom_fast()
    learned = {"vityazhiy"}
    assert wound_seconds(learned) < plain_s, (plain_s, wound_seconds(learned))
    assert ransom_fast(learned) < fast_s, (fast_s, ransom_fast(learned))

    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_hero_sci.db")
    await db.init_db()
    vk = 999807
    await db.create_player(vk, "Витязь", "polyane")
    await db.set_coords(vk, 30, 30)
    code = HEROES[0]["code"] if isinstance(HEROES[0], dict) else HEROES[0].code
    await db.unlock_hero(vk, code)
    await db.learn_science(vk, "vityazhiy")
    now = int(time.time())
    await db.wound_heroes(vk, [code])
    row = await db.get_hero(vk, code)
    left = row["wounded_until"] - now
    assert abs(left - wound_seconds({"vityazhiy"})) <= 3, left
    assert left < 8 * 3600, left
    print("  «Витяжий устав»: ранение {} ч и выкуп {} серебра — OK".format(
        round(left / 3600, 1), ransom_fast(learned)))


def main():
    """Раннер запускает файл целиком — здесь и прогоняются все проверки."""
    checks = [name for name in sorted(globals()) if name.startswith("test_")]
    for name in checks:
        globals()[name]()
        print("  ✓ {}".format(name))
    print("\nНОВЫЕ НАУКИ ПРОВЕРЕНЫ: {} наборов".format(len(checks)))


main()
