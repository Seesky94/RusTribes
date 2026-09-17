# -*- coding: utf-8 -*-
"""Казна лагеря увозится ратью по её грузоподъёмности, а не берётся целиком.

Грузоподъёмность — сумма по воинам (`game.units.army_carry`): пеший несёт 10,
конный 20, обозник 120, жрецы/целители/наёмники — ничего. Движок боя
ограничивает добычу этой суммой, а resolve_camp_destroy кладёт игроку именно
увезённое, а не полную казну.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from game.balance import CARRY_PER_CARRIER, CARRY_PER_MELEE
from game.battle import carry_capacity, resolve_pvp
from game.raids import camp_army, camp_loot


def test_carry_capacity_sums_over_units():
    assert carry_capacity({"melee": 6}) == 6 * CARRY_PER_MELEE
    assert carry_capacity({"melee": 6, "carrier": 5}) == 6 * CARRY_PER_MELEE + 5 * CARRY_PER_CARRIER
    # Жрецы, целители и наёмники добычи не увозят.
    assert carry_capacity({"caster": 40, "healer": 20, "mercenary": 30}) == 0


def test_camp_loot_capped_by_carry():
    """Казна больше грузоподъёмности отряда: уносится лишь сколько увезут."""
    guards = camp_army(300)
    loot_pool = camp_loot(300)
    # Отряд с перевесом, но обоза нет — несут только сами бойцы. Сорока мечей
    # хватало, покуда в игре была таблица перевесов рода над родом (+20%
    # пехоте против конницы лагеря); её убрали, и теперь нужен настоящий
    # перевес: тридцать пять мечей и полтора десятка птиц берут лагерь уверенно,
    # а их грузоподъёмность всё ещё меньше казны — то, ради чего эта проверка.
    army = {"melee": 35, "flying": 15}
    carry = carry_capacity(army)
    assert carry < sum(loot_pool.values()), (carry, loot_pool)
    report = resolve_pvp(
        dict(army), {"healer": 0, "caster": 0, "carrier": 0}, guards, 0,
        def_resources=dict(loot_pool), loot_share=1.0,
    )
    assert report["won"], report["power_a"]
    taken = sum(report["loot"].values())
    assert taken == carry, (taken, carry)
    assert taken < sum(loot_pool.values()), (taken, loot_pool)


def test_camp_loot_with_carriers_bigger():
    """Обозники увеличивают увозимую казну: тот же отряд, но с обозом."""
    guards = camp_army(300)
    loot_pool = camp_loot(300)
    army = {"melee": 35, "flying": 15}
    plain = resolve_pvp(
        dict(army), {"carrier": 0}, guards, 0,
        def_resources=dict(loot_pool), loot_share=1.0,
    )
    with_carry = resolve_pvp(
        dict(army), {"carrier": 2}, guards, 0,
        def_resources=dict(loot_pool), loot_share=1.0,
    )
    assert plain["won"] and with_carry["won"]
    assert sum(with_carry["loot"].values()) > sum(plain["loot"].values())


def test_honest_hints_in_screens():
    """Подсказки честны: называют грузоподъёмность рати, а не «базу»."""
    import inspect
    from screens import attacks as attacks_mod
    from screens import camp as camp_mod
    src_attacks = inspect.getsource(attacks_mod)
    assert "Добычу увозит рать" in src_attacks, "подсказка в планировщике атаки потерялась"
    src_camp = inspect.getsource(camp_mod)
    assert "унесёшь по грузоподъёмности рати" in src_camp, "пометка в карточке лагеря потерялась"
    assert "Казну увозит рать" in src_camp, "подсказка в экране состава потерялась"


if __name__ == "__main__":
    test_carry_capacity_sums_over_units()
    test_camp_loot_capped_by_carry()
    test_camp_loot_with_carriers_bigger()
    test_honest_hints_in_screens()
    print("ТЕСТЫ КАЗНЫ ЛАГЕРЯ: OK")
