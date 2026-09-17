# -*- coding: utf-8 -*-
"""Полевой бой и штурм города решаются по-разному.

Полевой бой (перехват рати или каравана, вылазка, деблокада, лагерь) — это
бой без стен: при равных силах исход должен быть почти жребием, иначе половина
игроков заранее знает, что проиграет.

Штурм города — другое дело: там за спиной ворота и Стена с прочностью, поэтому
равные силы должны оставаться за обороной, а чем крепче стена, тем увереннее
она держится и тем нужнее осадный обоз.
"""
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from game.battle import resolve_pvp, split_army
from game.estates import attack_measure

MIRROR = {"melee": 400, "ranged": 150, "cavalry": 120, "flying": 40, "carrier": 200,
          "healer": 20, "caster": 10}
SAMPLES = 60


def _fight(atk, deff, seed, **kw):
    random.seed(seed)
    combat, support = split_army(dict(atk))
    return resolve_pvp(combat, support, dict(deff), kw.pop("chastokol_level", 0),
                       march_kind=kw.pop("march_kind", "attack"), **kw)


def _stats(**kw):
    wins = 0
    lost_a = lost_d = 0
    for seed in range(SAMPLES):
        report = _fight(MIRROR, MIRROR, seed, **kw)
        wins += 1 if report["won"] else 0
        lost_a += sum(report["losses_a"].values())
        lost_d += sum(report["losses_d"].values())
    total = sum(MIRROR.values())
    return wins / SAMPLES, lost_a / SAMPLES / total, lost_d / SAMPLES / total


def test_equal_field_battle_is_a_coin_flip():
    rate, share_a, share_d = _stats(field=True, march_kind="intercept")
    assert 0.35 <= rate <= 0.65, f"равный полевой бой должен быть почти жребием, а не {rate:.0%}"
    # Потери сторон при равных силах совпадают: обе мерятся одной шкалой.
    assert abs(share_a - share_d) <= 0.03, (share_a, share_d)
    print(f"1. равный полевой бой: побед атакующего {rate:.0%} (жребий), "
          f"потери {share_a:.1%} / {share_d:.1%}: OK")


def test_equal_siege_stays_with_the_defender():
    """Город держится за оборону: без стены — крепче поля, со стеной — не взят.

    Раньше проверка требовала от бесстенного штурма победы атакующего не чаще
    35% — порог писался под город со стеной, а мерился на уровне стены 0, где
    стены нет вовсе. По факту движок обещает другое, и это и стережётся: у ворот
    (CITY_STORM_EDGE) оборона крепче поля, а со стеной при равенстве сил город
    не берут вовсе.
    """
    field_rate, _, _ = _stats(field=True, march_kind="intercept")
    wall_rate, _, _ = _stats(chastokol_level=0)
    assert wall_rate < field_rate, f"у ворот оборона должна держаться крепче поля: {wall_rate:.0%} vs {field_rate:.0%}"
    walled_rate, _, _ = _stats(chastokol_level=5)
    assert walled_rate == 0, f"равные рати не берут город со стеной, а вышло {walled_rate:.0%}"
    print(f"2. равный штурм: без стены побед атакующего {wall_rate:.0%} против {field_rate:.0%} в поле, "
          f"со стеной ур. 5 — {walled_rate:.0%}: OK")


def test_fortifications_matter():
    none_rate, _, lost_d_none = _stats(chastokol_level=0)
    mid_rate, _, lost_d_mid = _stats(chastokol_level=3)
    strong_rate, _, lost_d_strong = _stats(chastokol_level=5)
    assert mid_rate <= none_rate, f"стена должна помогать: {mid_rate:.0%} vs {none_rate:.0%}"
    assert strong_rate <= mid_rate, f"крепкая стена должна помогать сильнее: {strong_rate:.0%} vs {mid_rate:.0%}"
    # Оборона за стенами гибнет меньше: сила укреплений видна и в потерях.
    assert lost_d_strong < lost_d_none, (lost_d_strong, lost_d_none)
    print(f"3. стена: без неё {none_rate:.0%} · ур.3 {mid_rate:.0%} · ур.5 {strong_rate:.0%}; "
          f"потери обороны {lost_d_none:.1%} → {lost_d_strong:.1%}: OK")


def test_siege_train_is_what_takes_a_walled_city():
    """Город берут проломом: с осадным обозом и перевесом стена падает, без него — нет."""
    strong = {code: count * 2 for code, count in MIRROR.items()}

    def rate(**kw):
        wins = 0
        for seed in range(SAMPLES):
            wins += 1 if _fight(strong, MIRROR, seed, chastokol_level=5, **kw)["won"] else 0
        return wins / SAMPLES

    without = rate()
    with_train = rate(siege_train=True)
    assert without == 0, (f"без обоза стена должна устоять, а рать отойти: {without:.0%} побед")
    assert with_train > 0.5, (f"с осадным обозом стена должна падать: {with_train:.0%} побед")
    print(f"5. осадный обоз решает: с обозом {with_train:.0%} побед, без него {without:.0%} "
          f"(стена устояла): OK")


def test_advantage_still_wins_in_the_field():
    """Жребий — только при равенстве: перевес по-прежнему решает исход."""
    strong = {code: count * 2 for code, count in MIRROR.items()}
    wins = 0
    for seed in range(SAMPLES):
        report = _fight(strong, MIRROR, seed, field=True, march_kind="intercept")
        wins += 1 if report["won"] else 0
    assert wins == SAMPLES, f"двойной перевес в поле должен побеждать всегда, а победил {wins}/{SAMPLES}"
    print(f"4. двойной перевес в поле: побед {wins}/{SAMPLES}: OK")


test_equal_field_battle_is_a_coin_flip()
test_equal_siege_stays_with_the_defender()
test_fortifications_matter()
test_advantage_still_wins_in_the_field()
test_siege_train_is_what_takes_a_walled_city()
print("\nПроверки полевого боя и штурма пройдены.")
