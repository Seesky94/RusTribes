# -*- coding: utf-8 -*-
"""Грузоподъёмность — стат каждого рода, а не тайное число обоза.

Раньше лимит добычи считался по числу обозников плюс «база рати». Теперь у
каждого рода своя ноша (`UnitSlot.capacity`), а вместимость рати — их сумма
(`game.units.army_carry`). Тест сторожит и числа, и то, что они реально
используются: карточка рода показывает стат, движок боя и курганы считают по
нему же, а не по своей копии.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from game.balance import (CARRY_PER_CARRIER, CARRY_PER_CAVALRY, CARRY_PER_FLYING,
                          CARRY_PER_MELEE, CARRY_PER_RANGED)
from game.units import UNITS, UNIT_BY_CODE, army_carry

EXPECTED = {
    "carrier": CARRY_PER_CARRIER,
    "melee": CARRY_PER_MELEE,
    "cavalry": CARRY_PER_CAVALRY,
    "ranged": CARRY_PER_RANGED,
    "flying": CARRY_PER_FLYING,
    "healer": 0,
    "caster": 0,
    "mercenary": 0,
}


def test_every_unit_has_a_carry_stat():
    assert {u.code for u in UNITS} == set(EXPECTED), sorted(u.code for u in UNITS)
    for u in UNITS:
        assert u.capacity == EXPECTED[u.code], (u.code, u.capacity, EXPECTED[u.code])
    # Обоз везёт больше всех, конный — больше пешего: в этом смысл родов.
    assert (UNIT_BY_CODE["carrier"].capacity > UNIT_BY_CODE["cavalry"].capacity
            > UNIT_BY_CODE["melee"].capacity > UNIT_BY_CODE["flying"].capacity)
    print("1. у каждого рода есть грузоподъёмность: OK")


def test_army_carry_sums_over_units():
    assert army_carry({"melee": 10}) == 10 * CARRY_PER_MELEE
    assert army_carry({"melee": 10, "carrier": 3, "flying": 5}) == \
        10 * CARRY_PER_MELEE + 3 * CARRY_PER_CARRIER + 5 * CARRY_PER_FLYING
    # Жрецы, целители и наёмники не несут ничего.
    assert army_carry({"caster": 90, "healer": 40, "mercenary": 25}) == 0
    # Отрицательные и неизвестные коды не ломают счёт.
    assert army_carry({"melee": -5, "неведомый_род": 100}) == 0
    assert army_carry({}) == 0
    # Множитель витязей/знамён работает.
    assert army_carry({"carrier": 2}, 1.5) == int(2 * CARRY_PER_CARRIER * 1.5)
    print("2. вместимость рати — сумма по родам: OK")


def test_engine_and_kurgans_use_the_same_stat():
    from game.battle import carry_capacity as battle_carry
    from game.kurgans import carry_capacity as kurgan_carry
    army = {"melee": 7, "cavalry": 4, "carrier": 5}
    assert battle_carry(army) == army_carry(army)
    assert kurgan_carry(army) == army_carry(army)
    print("3. бой и курганы считают той же мерой: OK")


def test_card_shows_the_stat_for_every_unit():
    from screens.army import carry_note
    for u in UNITS:
        note = carry_note(u)
        assert "Грузоподъёмность" in note, (u.code, note)
        assert str(u.capacity) in note, (u.code, note)
    print("4. карточка рода показывает грузоподъёмность: OK")


if __name__ == "__main__":
    test_every_unit_has_a_carry_stat()
    test_army_carry_sums_over_units()
    test_engine_and_kurgans_use_the_same_stat()
    test_card_shows_the_stat_for_every_unit()
    print("\nТЕСТЫ ГРУЗОПОДЪЁМНОСТИ РОДОВ: OK")
