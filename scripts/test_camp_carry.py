# -*- coding: utf-8 -*-
"""Казна лагеря увозится обозом, а не берётся целиком.

Проверяет честность похода на лагерь ватаги: движок боя уже ограничивает
добычу грузоподъёмностью отряда (база 350 + 120 за обозника), а
resolve_camp_destroy кладёт игроку именно увезённое, а не полную казну.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from game.battle import carry_capacity, resolve_pvp
from game.raids import camp_army, camp_loot


def test_carry_capacity_no_carriers():
    assert carry_capacity({"melee": 6}) == 350
    assert carry_capacity({"melee": 6, "carrier": 5}) == 350 + 5 * 120


def test_camp_loot_capped_by_carry():
    """Лагерь с казной больше базы: без обозников уносится лишь 350."""
    guards = camp_army(300)
    loot_pool = camp_loot(300)
    assert loot_pool["gold"] > 350, loot_pool
    # Атакующая рать сильнее охраны (стрелки охраны бьют больно), но без обозников.
    report = resolve_pvp(
        {"melee": 500}, {"healer": 0, "caster": 0, "carrier": 0}, guards, 0,
        def_resources=loot_pool, loot_share=1.0,
    )
    assert report["won"], report["power_a"]
    taken = sum(report["loot"].values())
    assert taken <= 350, (taken, report["loot"])


def test_camp_loot_with_carriers_bigger():
    """Обозники увеличивают увозимую казну пропорционально грузу."""
    guards = camp_army(300)
    loot_pool = camp_loot(300)
    plain = resolve_pvp(
        {"melee": 500}, {"carrier": 0}, guards, 0,
        def_resources=loot_pool, loot_share=1.0,
    )
    with_carry = resolve_pvp(
        {"melee": 500}, {"carrier": 10}, guards, 0,
        def_resources=loot_pool, loot_share=1.0,
    )
    assert plain["won"] and with_carry["won"]
    assert sum(with_carry["loot"].values()) > sum(plain["loot"].values())


def test_honest_hints_in_screens():
    """Подсказки честны: планировщик атаки и экраны лагеря упоминают обоз."""
    import inspect
    from screens import attacks as attacks_mod
    from screens import camp as camp_mod
    src_attacks = inspect.getsource(attacks_mod)
    assert "Добычу увозит обоз" in src_attacks, "подсказка в планировщике атаки потерялась"
    src_camp = inspect.getsource(camp_mod)
    assert "унесёшь по грузоподъёмности" in src_camp, "пометка в карточке лагеря потерялась"
    assert "Казну увозит обоз" in src_camp, "подсказка в экране состава потерялась"


if __name__ == "__main__":
    test_carry_capacity_no_carriers()
    test_camp_loot_capped_by_carry()
    test_camp_loot_with_carriers_bigger()
    test_honest_hints_in_screens()
    print("ТЕСТЫ КАЗНЫ ЛАГЕРЯ: OK")
