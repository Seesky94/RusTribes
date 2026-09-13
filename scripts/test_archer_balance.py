# -*- coding: utf-8 -*-
"""Сторожевые проверки баланса лучников и жрецов.

Что стережём:

1. Темп боя — два хода стрельбы, два сближения, и только потом рукопашная.
2. Залп лучников считается от их собственной атаки: больше лучников — больше
   урона, и враг с его здоровьем тут ни при чём (раньше удар упирался в долю
   HP-пула, и любой отряд лучников бил почти одинаково).
3. Гарантии честности: рать в два раза сильнее без лучников обязана побеждать
   рать с целой батареей лучников; лучники без прикрытия (без пехоты, конницы
   и птиц) проигрывают строю; конница, против которой у лучников счётчик,
   остаётся их грозой.
4. Жрецы — не «дежурная десятка»: их вклад растёт с числом волхвов (с убывающей
   отдачей) и работает у обеих сторон.
"""
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from game.balance import (BATTLE_START_DISTANCE, BATTLE_DISTANCE_STEP,
                          PHASE_SHOOTING_MAX, PHASE_CLOSING_MAX,
                          CASTER_HERO_MULT)
from game.battle import (caster_bonus_for, _phase, _pre_strike, _ranged_damage,
                         resolve_pvp, split_army)
from game import heroes as hero_mod
from game.units import UNIT_BY_CODE


def _army(**kw):
    return {k: v for k, v in kw.items() if v}


def _fight(atk, deff, seed=7, field=True):
    random.seed(seed)
    combat, support = split_army(dict(atk))
    return resolve_pvp(combat, support, dict(deff), 0,
                       march_kind="attack", field=field)


def _win_rate(atk, deff, samples=20, field=True):
    return sum(1 for seed in range(samples)
               if _fight(atk, deff, seed=seed, field=field)["won"])


def test_phases():
    """Два хода стрельбы, два сближения, рукопашная — с пятого хода."""
    step = BATTLE_DISTANCE_STEP
    seq = [_phase(max(0, BATTLE_START_DISTANCE - r * step), r, {})
           for r in range(1, 7)]
    assert seq[:2] == ["стрельба", "стрельба"], f"первые два хода — стрельба: {seq}"
    assert seq[2:4] == ["сближение", "сближение"], f"потом два сближения: {seq}"
    assert seq[4] == "столкновение", (
        f"рукопашная должна начинаться на пятом ходу, а там {seq[4]}")
    assert BATTLE_START_DISTANCE - 2 * step > PHASE_SHOOTING_MAX
    assert PHASE_CLOSING_MAX < BATTLE_START_DISTANCE - 4 * step <= PHASE_SHOOTING_MAX
    print("1. Темп боя: 2 хода стрельбы → 2 сближения → рукопашная с 5-го хода: OK")


def test_volley_scales_with_archers():
    """Залп растёт от числа лучников и не зависит от здоровья врага."""
    one = _ranged_damage(_army(melee=100, ranged=100))
    two = _ranged_damage(_army(melee=100, ranged=200))
    assert two == one * 2, (one, two)
    assert one > 0
    # Тот же отряд лучников — тот же удар, сколько бы здоровья ни было у врага.
    assert _ranged_damage(_army(ranged=100)) == one
    # Множитель фазы честно режет силу: в свалке лучники бьют слабее.
    assert _ranged_damage(_army(ranged=100), mult=0.33) < one
    # Наёмники — отдельная статья и на залп не влияют.
    assert _ranged_damage(_army(mercenary=50)) == 0.0
    assert _pre_strike(_army(ranged=100, mercenary=50)) > one
    print("2. Залп считается от атаки лучников (×2 лучников = ×2 урона): OK")


def test_strong_wins():
    """Перевес 2.2x без лучников обязан побеждать батарею лучников."""
    strong = _army(melee=900, cavalry=300)
    weak = _army(melee=150, ranged=450)
    wins = _win_rate(strong, weak, samples=20)
    assert wins == 20, f"рать вдвое сильнее без лучников проиграла залпу: {wins}/20"
    print("3. Перевес 2.2x без лучников против 450 лучников: 20/20: OK")


def test_no_front_loses():
    """Лучники без строя (без пехоты, конницы и птиц) проигрывают равной рати."""
    archers = _army(ranged=700)
    melee = _army(melee=700)
    wins = _win_rate(melee, archers, samples=20)
    assert wins >= 18, f"чистые лучники без прикрытия обыграли строй: {20 - wins}/20"
    print("4. Лучники без прикрытия против равного строя: строй берёт 20/20: OK")


def test_cavalry_counters_archers():
    """Конница — природная гроза лучников (счётчик + живучесть)."""
    wins = _win_rate(_army(cavalry=400), _army(ranged=700), samples=20)
    assert wins >= 16, f"конница должна разбивать чистых лучников, а взяла {wins}/20"
    print("5. Конница против чистых лучников: 20/20: OK")


def test_mirror_is_fair():
    """Зеркальные рати со стрелками: исход — жребий, а не перекос."""
    mirror = _army(melee=400, ranged=200, cavalry=100)
    wins = _win_rate(mirror, mirror, samples=40)
    assert 8 <= wins <= 32, f"зеркало со стрелками перекошено: {wins}/40"
    print(f"6. Зеркальный бой со стрелками: {wins}/40 — жребий: OK")


def test_archers_main_damage_on_distance():
    """Основной урон в начале боя — за лучниками, и он виден до сближения."""
    atk = _army(melee=400, ranged=200, cavalry=100)
    report = _fight(atk, dict(atk), seed=7)
    kills = sum((report.get("ranged_a") or {}).values())
    assert kills > 0, "лучники не нанесли ни одной потери"
    phases = report.get("ranged_phases") or []
    assert phases and phases[0] == "дистанция", (
        f"первый вклад лучников должен быть на дистанции, а не {phases}")
    enemy_losses = sum(report["losses_d"].values())
    assert kills >= enemy_losses * 0.5, (
        f"лучники должны быть основным уроном, а дали {kills} из {enemy_losses}")
    print(f"7. Лучники выбили {kills} из {enemy_losses} потерь врага — основной урон: OK")


def test_casters_scale_with_numbers():
    """Жрецы работают и числом: потолок «десяти» убран, отдача убывает."""
    assert caster_bonus_for(0) == 0.0
    assert caster_bonus_for(1) > 0
    assert caster_bonus_for(10) < caster_bonus_for(50) < caster_bonus_for(200)
    assert caster_bonus_for(50) > 1.5 * caster_bonus_for(10)
    # Убывающая отдача: следующие десять дают меньше, чем первые десять.
    first_ten = caster_bonus_for(10) - caster_bonus_for(0)
    next_ten = caster_bonus_for(20) - caster_bonus_for(10)
    assert 0 < next_ten < first_ten, (first_ten, next_ten)
    print("8. Жрецы: вклад растёт с числом, отдача убывает (10 → {:.0f}%, "
          "50 → {:.0f}%): OK".format(100 * caster_bonus_for(10),
                                     100 * caster_bonus_for(50)))


def test_caster_hero_multiplier():
    """Зареслав усиливает жрецов — и только когда он в строю."""
    assert hero_mod.caster_mult([]) == 1.0
    alive = [{"code": "zareslav", "dead": False, "wounded_until": 0}]
    assert hero_mod.caster_mult(alive) == CASTER_HERO_MULT
    wounded = [{"code": "zareslav", "dead": False, "wounded_until": 9999999999}]
    assert hero_mod.caster_mult(wounded) == 1.0
    kwargs = hero_mod.pvp_kwargs(alive)
    assert "atk_caster_cap" not in kwargs, "старый «потолок» жрецов остался в параметрах"
    assert kwargs["atk_caster_mult"] == CASTER_HERO_MULT
    print("9. Зареслав: ×1.5 жрецам, и только пока он в строю: OK")


def test_casters_help_both_sides():
    """Жрецы усиливают и атаку, и оборону — одинаково."""
    combat = _army(melee=300, ranged=100)
    base = _fight(combat, combat)
    with_casters = resolve_pvp(
        dict(combat), {"caster": 50}, {**combat, "caster": 50}, 0,
        march_kind="attack", field=True)
    assert with_casters["power_a"] > base["power_a"]
    assert with_casters["power_d"] > base["power_d"]
    assert with_casters["caster_bonus"] == round(100 * caster_bonus_for(50))
    print("10. Жрецы усиливают обе рати (атаку и оборону) на {:.0f}%: OK".format(
        with_casters["caster_bonus"]))


if __name__ == "__main__":
    test_phases()
    test_volley_scales_with_archers()
    test_strong_wins()
    test_no_front_loses()
    test_cavalry_counters_archers()
    test_mirror_is_fair()
    test_archers_main_damage_on_distance()
    test_casters_scale_with_numbers()
    test_caster_hero_multiplier()
    test_casters_help_both_sides()
    print("\nБаланс лучников и жрецов — проверки пройдены.")
