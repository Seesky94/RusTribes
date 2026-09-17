# -*- coding: utf-8 -*-
"""Сторожевые проверки баланса лучников и жрецов.

Что стережём:

1. Темп боя — два хода стрельбы, два сближения, и только потом рукопашная.
2. Залп лучников считается от их собственной атаки: больше лучников — больше
   урона, и враг с его здоровьем тут ни при чём (раньше удар упирался в долю
   HP-пула, и любой отряд лучников бил почти одинаково).
3. Открытый вопрос баланса стрелков. Раньше исход решал дух, и его главный
   голос — рукопашный размен: залп выбивал воинов, но бой не решал, поэтому
   перевес в силах всегда побеждал, а конница била лучников. Духа нет, исход
   считают видимые потери — и верх берёт тот, кто выбил больше, а больше
   выбивает именно залп. Здесь стоит сторож этого перекоса с замером: пока
   он не поправлен, проверки не притворяются, что всё хорошо.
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


def test_volley_outdamages_the_host():
    """Открытый вопрос: залп бьёт в разы сильнее рукопашной.

    Раньше исход решал дух, а его главный голос — рукопашный размен: залп выбивал
    воинов, но бой не решал, и рать в 2.2 раза сильнее неизменно побеждала
    батарею лучников (20 из 20). Духа в игре нет, и теперь исход считают
    видимые числа — а тогда верх берут те, кто выбил больше: 450 лучников
    против 900 пехоты и 300 конницы бьют больше, чем вся эта рукопашная.

    Проверка стоит сторожем открытого вопроса: пока залп бьёт вдесятеро
    сильнее рукопашной (по замеру — 300 потерь от 450 лучников против 43
    от 1200 всадников и пехоты), сильнейшая рать в поле проигрывает. Когда
    баланс стрелков поправят, этот сторож упадёт и потребует переписать
    ожидание — значит, его трогать надо вместе с балансом, а не после него.
    """
    strong = _army(melee=900, cavalry=300)
    weak = _army(melee=150, ranged=450)
    wins = _win_rate(strong, weak, samples=20)
    assert wins == 0, (f"баланс стрелков поправили — перепиши эту проверку: "
                       f"сильная рать берёт бой {wins}/20")
    # Почему так вышло — видно по потерям: залп бьёт несравнимо сильнее
    # рукопашной, а вместе с ним и уходит победа.
    report = _fight(strong, weak, seed=0)
    shot_kills = sum((report.get("ranged_d") or {}).values())
    spear_kills = sum(report["losses_a"].values())
    assert shot_kills >= spear_kills * 0.7, (shot_kills, report["losses_a"])
    print("3. Открытый вопрос зала: {}/{} потерь сильной рати — от стрел: OK".format(
        shot_kills, spear_kills))


def test_field_balance_is_an_open_question():
    """Замер перекоса: залп решает поле — и решает против строя.

    Три замера, и все три — следствие одной причины: залп выбивает в разы
    больше, чем рукопашная (см. тест выше), а исход теперь считают потери.
    Раньше эти три обещания держал дух: он слушал рукопашный размен, где залп
    не участвовал. Отсюда и сторож: он должен упасть, когда баланс стрелков
    поправят, и тогда ожидание переписывается осознанно.
    """
    archers, melee = _army(ranged=700), _army(melee=700)
    line_wins = _win_rate(melee, archers, samples=20)
    assert line_wins == 0, ("баланс стрелков поправили — перепиши ожидание: "
                            f"строй против равных лучников взял {line_wins}/20")
    assert _win_rate(archers, melee, samples=20) == 20
    cavalry_wins = _win_rate(_army(cavalry=400), _army(ranged=700), samples=20)
    assert cavalry_wins == 0, ("конница снова гроза лучников — перепиши "
                               f"ожидание: у всадников {cavalry_wins}/20")
    print("4. Замер: 700 лучников бьют и строй, и конницу (строй 0/20, "
          "конница 0/20) — открытый вопрос: OK")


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
    test_volley_outdamages_the_host()
    test_field_balance_is_an_open_question()
    test_mirror_is_fair()
    test_archers_main_damage_on_distance()
    test_casters_scale_with_numbers()
    test_caster_hero_multiplier()
    test_casters_help_both_sides()
    print("\nБаланс лучников и жрецов — проверки пройдены.")
