"""Проверка особых навыков родов в бою.

- Стрелки и наёмники бьют до общего обмена (первый залп / стеклянная пушка).
- Обозники — небоевой род: урон в бою на себя не принимают.
- Птицы «Глаз князя»: снижают бонус врага против родов (детерминированно проверяемо).
- Пехота «Ощетиненный строй» и конница «Удар с ходу»: пороги в константах
  схемы боя включены и не ломают исход боя с обеими сторонами.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from game.battle import (_pre_strike, _kill_by_health, INFANTRY_SHIELD,
                         resolve_pvp, COMBAT_SLOTS)
from game.units import UNIT_BY_CODE, UNITS


def test_no_unique_slot():
    """Уникальное войско убрано: его нет ни в юнитах, ни в боевых слотах."""
    assert "unique" not in UNIT_BY_CODE
    assert "unique" not in COMBAT_SLOTS
    assert all(u.code != "unique" for u in UNITS)


def test_pre_strike_fires():
    merc = _pre_strike({"mercenary": 10})
    # Залп считается от атаки самих лучников, а не от здоровья врага.
    ranged = _pre_strike({"ranged": 10})
    assert merc > 0, "наёмники должны бить до обмена"
    assert ranged > 0, "стрелки тоже должны бить до обмена"


def test_carrier_not_in_combat():
    """Обозники — небоевой род: урон целиком уходит боевым родам, обоз цел."""
    army = {"carrier": 10, "melee": 5}
    _kill_by_health(army, 300)
    # Урон 300 должен выкосить пехоту (5×10 хп = 50) и НЕ тронуть обозников.
    assert army["melee"] == 0
    assert army["carrier"] == 10


def test_flying_suppresses_counters():
    """Птицы «Глаз князя»: бонус атакующего против родов приглушён, когда птицы на стороне обороны."""
    no_bird = resolve_pvp({"melee": 60}, {}, {"cavalry": 60}, 0)
    with_bird = resolve_pvp({"melee": 60}, {}, {"cavalry": 60, "flying": 20}, 0)
    # Пехота эффективна против конницы → атакующий получает бонус против рода 20.
    assert no_bird["turns"][0]["bonus_a"] >= 20, no_bird["turns"][0]
    assert with_bird["turns"][0]["bonus_a"] < no_bird["turns"][0]["bonus_a"], (
        with_bird["turns"][0], no_bird["turns"][0])


def test_skills_do_not_break_battle():
    """Навыки включены: бой с пехотой и конницей с обеих сторон проходит."""
    report = resolve_pvp({"melee": 50, "cavalry": 20}, {},
                         {"melee": 40, "cavalry": 15}, 0)
    assert report["turns"], "бой должен идти по ходам"
    assert report["turns"][0]["formation_a"] and report["turns"][0]["formation_d"]


if __name__ == "__main__":
    test_no_unique_slot()
    test_pre_strike_fires()
    test_carrier_not_in_combat()
    test_flying_suppresses_counters()
    test_skills_do_not_break_battle()
    print("Особые навыки родов работают: OK")