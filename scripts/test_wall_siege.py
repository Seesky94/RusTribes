# -*- coding: utf-8 -*-
"""Стена городища: прочность, перки уровней и пролом.

Проверяем то, ради чего стена перестала быть процентом к обороне:

  * у стены есть прочность, и она растёт с уровнем («Земляной вал» и наука
    «Крепостное дело» усиливают саму стену, а не оборону вообще);
  * карточка здания говорит правду — настоящие проценты и настоящую прочность
    вместо старого «оборона +100» за уровень;
  * пока стена цела, гарнизон за ней держится, и равный приступ город не берёт;
  * стена падает от осадного обоза (марш «Осада») и перевеса в силах, а на
    «приступ» одними топорами — нет;
  * в отчёте и летописи видно, что стало со стеной, а не непонятный процент.
"""
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import game.battle as b
from game.buildings import BUILDING_BY_CODE
from game.wall import (
    defense_lines, new_level_text, wall_defense_mult, wall_hp, wall_perks, wall_title,
)

MIRROR = {"melee": 800, "ranged": 300, "cavalry": 240, "flying": 80,
          "carrier": 400, "healer": 40, "caster": 20}
SAMPLES = 24


def _fight(atk, deff, seed, level, train=False, kind="attack"):
    random.seed(seed)
    combat, support = b.split_army(dict(atk))
    return b.resolve_pvp(combat, support, dict(deff), level, march_kind=kind,
                         siege_train=train,
                         atk_power_mult=1.15 if kind == "siege" else 1.0)


def _rate(level, mult=1.0, train=False, samples=SAMPLES, kind="attack"):
    atk = {code: int(count * mult) for code, count in MIRROR.items()}
    wins = breached = 0
    for seed in range(samples):
        report = _fight(atk, MIRROR, seed, level, train=train, kind=kind)
        wins += 1 if report["won"] else 0
        wall = report.get("wall") or {}
        breached += 1 if wall.get("breached") else 0
    return wins / samples, breached / samples


def test_wall_strength_grows_with_level():
    hp = [wall_hp(level) for level in range(1, 11)]
    assert hp == sorted(hp) and hp[0] < hp[-1], hp
    # «Земляной вал» (IV уровень) усиливает саму стену, а не оборону вообще.
    assert wall_hp(4) > wall_hp(3) * 1.9, (wall_hp(3), wall_hp(4))
    # «Крепостное дело» — про прочность стены, а не про проценты обороны.
    assert wall_hp(5, {"krepostnoe"}) == round(wall_hp(5) * 1.25), wall_hp(5, {"krepostnoe"})
    assert wall_defense_mult(0) == 1.0 and wall_defense_mult(10) < 1.5
    assert wall_hp(0) == 0 and defense_lines(0) == []
    print("1. прочность и перки растут с уровнем, «Крепостное дело» крепит стену: OK")


def test_building_card_tells_the_truth():
    """Карточка здания обещала «оборона +100» за уровень, а стена давала +6%."""
    from screens.construction import building_parameter_text
    wall = BUILDING_BY_CODE["chastokol"]
    assert wall.title == "Стена", wall.title
    text = building_parameter_text(wall, 3, "polyane")
    assert "оборона города +9%" in text, text
    assert "прочность стены {}".format(wall_hp(3)) in text, text
    assert "залп со стены" in text, text
    assert "+100" not in text, text
    # Усиления идут столбиком, а не одной длинной строкой вправо: у стены
    # верхних уровней перков столько, что строка уезжала за край экрана.
    lines = building_parameter_text(wall, 6, "polyane").split("\n")
    assert len(lines) >= 4, lines
    assert all(line.strip().startswith("•") or line.rstrip().endswith(":")
               for line in lines), lines
    assert "Земляной вал" in (new_level_text(4) or ""), new_level_text(4)
    assert wall_title(5).startswith("Стена ур. 5"), wall_title(5)
    # «🎁 Новое» — только у своего здания: перк стены не должен прилипать
    # к дому, пшням и прочим постройкам (раньше прилипал ко всем).
    from game.buildings import new_level_text as building_new_level_text
    assert building_new_level_text(wall, 4) == new_level_text(4)
    for other in ("izby", "pashni", "kapishche", "dvor_volkhvov", "kleti"):
        assert building_new_level_text(BUILDING_BY_CODE[other], 4) is None, other
    print("2. карточка стены показывает настоящие числа уровня: OK")


def test_equal_assault_cannot_take_a_walled_city():
    """Равные рати: стена держит, и одиночный приступ город не берёт."""
    without_wall, _ = _rate(0, kind="attack")
    for level in (2, 3, 5, 8):
        rate, breached = _rate(level, kind="attack")
        assert rate == 0, f"стена ур.{level} не должна падать от равной рати: {rate:.0%}"
        assert breached == 0, f"пролом без перевеса: уровень {level}, {breached:.0%}"
        assert rate < without_wall, (rate, without_wall)
    print("3. равный приступ: без стены {} · со стеной 2/3/5/8 — 0%: OK".format(
        f"{without_wall:.0%}"))


def test_wall_holds_the_garrison_and_says_so_in_the_report():
    """За целой стеной гарнизон не разбегается — и отчёт говорит об этом."""
    report = _fight(MIRROR, MIRROR, 3, 5, train=False)
    assert report["won"] is False, "равный приступ не должен брать город"
    wall = report.get("wall") or {}
    assert wall.get("hp_left", 0) > 0 and not wall.get("breached"), wall
    attacker = b.format_for_attacker(report, "Муром", "Фёдор")
    defender = b.format_for_defender(report, "Муром")
    assert "Стена ур. 5" in attacker, attacker
    assert "пролом не сделан" in attacker, attacker
    assert "Защита городища «Муром»" in defender, defender[:80]
    assert "🏰" in defender, defender
    print("4. стена держит гарнизон, отчёт объясняет исход приступа: OK")


def test_siege_train_breaks_a_mid_wall():
    """Стену ломают обозом и перевесом: осадный марш берёт то, что приступ не берёт."""
    strong = {code: int(count * 1.5) for code, count in MIRROR.items()}
    plain, _ = _rate(5, mult=1.5, train=False, samples=SAMPLES, kind="attack")
    with_train, breached = _rate(5, mult=1.5, train=True, samples=SAMPLES, kind="siege")
    assert plain == 0, f"одними топорами стену ур.5 не сломать: {plain:.0%}"
    assert with_train > 0.5, f"осадный обоз должен брать стену ур.5: {with_train:.0%}"
    assert breached > 0.5, breached
    report = _fight(strong, MIRROR, 1, 5, train=True, kind="siege")
    wall = report.get("wall") or {}
    assert wall.get("train") is True, wall
    if wall.get("breached"):
        assert isinstance(wall.get("breach_round"), int) and wall["breach_round"] > 0, wall
        text = b.format_for_attacker(report, "Муром", "Фёдор")
        assert "проломлена на" in text, text
    print("5. осадный обоз ломает стену, а приступ — нет: OK")


def test_stone_wall_needs_the_siege_train():
    """X уровень — каменная стена: на приступ её не сломать, с обозом — можно."""
    huge = {code: int(count * 3) for code, count in MIRROR.items()}
    _, breached_without = _rate(10, mult=3.0, train=False, samples=8, kind="attack")
    _, breached_with = _rate(10, mult=3.0, train=True, samples=8, kind="siege")
    assert breached_without == 0, f"без обоза каменную стену не проломить: {breached_without:.0%}"
    assert breached_with > 0, "с обозом и большой ратью пролом должен быть возможен"
    print("6. каменная стена: без обоза пролома нет, с обозом — есть: OK")


def test_ladders_cost_the_attackers_lives():
    """«Смола и камни»: пока стена стоит, штурмующие гибнут на лестницах."""
    killers = 0
    for seed in range(12):
        report = _fight(MIRROR, MIRROR, seed, 5, train=False)
        killers += (report.get("wall") or {}).get("ladder_kills", 0)
    assert killers > 0, "перк лестниц должен снимать воинов у штурмующих"
    report = _fight(MIRROR, MIRROR, 1, 1, train=False)
    assert (report.get("wall") or {}).get("ladder_kills", 0) == 0, \
        "до V уровня лестницы ничего не стоят"
    print("7. лестницы (V уровень) стоят штурмующим жизней: OK")


def test_field_battles_are_not_touched_by_the_wall():
    """В поле стены нет: тот же бой с уровнем стены идёт как полевой."""
    strong = {code: int(count * 2) for code, count in MIRROR.items()}
    for seed in range(12):
        random.seed(seed)
        combat, support = b.split_army(dict(strong))
        report = b.resolve_pvp(combat, support, dict(MIRROR), 8, march_kind="intercept",
                               field=True)
        assert report.get("wall") is None, "в чистом поле стены быть не может"
        assert report["won"] is True, "двойной перевес в поле побеждает"
    print("8. полевой бой стены не знает: OK")


test_wall_strength_grows_with_level()
test_building_card_tells_the_truth()
test_equal_assault_cannot_take_a_walled_city()
test_wall_holds_the_garrison_and_says_so_in_the_report()
test_siege_train_breaks_a_mid_wall()
test_stone_wall_needs_the_siege_train()
test_ladders_cost_the_attackers_lives()
test_field_battles_are_not_touched_by_the_wall()
print("\nСтена, перки уровней и пролом — проверки пройдены.")
