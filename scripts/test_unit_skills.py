"""Проверка особых навыков родов в бою.

- Стрелки и наёмники бьют до общего обмена (первый залп / стеклянная пушка).
- Обозники — небоевой род: урон в бою на себя не принимают.
- Птицы: срывают чужое построение (щит пехоты и разгон конницы врага) и
  бьют чужих лучников — детерминированно проверяемо.
- Пехота «Строй щитов» и конница «Первый наскок»: пороги в константах
  схемы боя включены и не ломают исход боя с обеими сторонами.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from game.balance import (FLYING_HUNT_CONTESTED, FLYING_HUNT_CONTESTED_EDGE,
                          FLYING_HUNT_PER_BIRD)
from game.battle import (_pre_strike, _kill_by_health, _flying_hunt,
                         INFANTRY_SHIELD, resolve_pvp, COMBAT_SLOTS)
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


def test_flying_suppresses_formation():
    """Птицы срывают чужое построение: щит пехоты и разгон конницы врага слабеют.

    Раньше подавление срезало таблицу перевесов рода над родом — той таблицы
    в игре больше нет, а работа птиц осталась: в воздухе они мешают врагу
    строиться. Проверяем по самому бою: с птицами у обороны защитник теряет
    меньше, чем без них.
    """
    no_bird = resolve_pvp({"cavalry": 120}, {}, {"melee": 400}, 0)
    with_bird = resolve_pvp({"cavalry": 120}, {}, {"melee": 400, "flying": 30}, 0)
    lost_without = sum(no_bird["losses_d"].values())
    lost_with = sum(with_bird["losses_d"].values())
    assert lost_with < lost_without, (lost_with, lost_without, no_bird["turns"][0])
    # И у атакующего подавление работает по тому же месту — построению обороны.
    shielded = resolve_pvp({"cavalry": 120}, {}, {"melee": 400}, 0)
    suppressed = resolve_pvp({"cavalry": 120, "flying": 30}, {}, {"melee": 400}, 0)
    assert sum(suppressed["losses_a"].values()) >= sum(shielded["losses_a"].values()), (
        suppressed["losses_a"], shielded["losses_a"])


def test_flying_hunts_archers():
    """Соколиная охота: птицы бьют чужих лучников, а не гасят их залп.

    Работа стаи считается по живому числу лучников врага: одна птица снимает
    за ход FLYING_HUNT_PER_BIRD стрелка. Небо бывает чужим — если вражеская стая
    вдвое больше, охота идёт вполсилы; а соколы Высогора Птицелова хозяева в
    любом небе. Порог двойной нарочно: при равных стаях обе бьют в полную силу,
    иначе перевес в одну птицу удваивал бы работу одной стороны.
    """
    assert _flying_hunt({"flying": 100}, {"ranged": 300}) == 100 * FLYING_HUNT_PER_BIRD
    parity = _flying_hunt({"flying": 100}, {"ranged": 300, "flying": 100})
    assert parity == 100 * FLYING_HUNT_PER_BIRD, parity
    assert _flying_hunt({"flying": 100}, {"ranged": 300, "flying": 3}) == 100 * FLYING_HUNT_PER_BIRD, \
        "чужая стая меньше нашей небо не отбирает"
    big = int(100 * FLYING_HUNT_CONTESTED_EDGE)
    contested = _flying_hunt({"flying": 100}, {"ranged": 300, "flying": big})
    assert contested == 100 * FLYING_HUNT_PER_BIRD * FLYING_HUNT_CONTESTED, contested
    assert _flying_hunt({"flying": 100}, {"ranged": 300, "flying": 500}, True) == 100 * FLYING_HUNT_PER_BIRD, \
        "соколы витязя не делят небо ни с кем"
    assert _flying_hunt({"flying": 100}, {}) == 0.0, "нет лучников — некого клевать"
    assert _flying_hunt({}, {"ranged": 300}) == 0.0, "нет птиц — нет охоты"
    assert _flying_hunt({"flying": 10 ** 4}, {"ranged": 5}) == 5.0, \
        "больше, чем лучников есть, сбить нельзя"
    # И в самом бою: у врага-лучника остаётся меньше стрелков — на счёте охоты.
    report = resolve_pvp({"flying": 300}, {}, {"ranged": 400, "melee": 200}, 0)
    hunted = sum((report.get("hunt_a") or {}).values())
    assert hunted > 0, report.get("hunt_a")
    assert report["losses_d"].get("ranged", 0) >= hunted, report["losses_d"]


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
    test_flying_suppresses_formation()
    test_flying_hunts_archers()
    test_skills_do_not_break_battle()
    print("Особые навыки родов работают: OK")