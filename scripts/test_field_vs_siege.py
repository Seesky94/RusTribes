# -*- coding: utf-8 -*-
"""Полевой бой и штурм города решаются по-разному.

Полевой бой (перехват рати или каравана, вылазка, деблокада, лагерь) — это
бой без стен: при равных силах исход должен быть почти жребием, иначе половина
игроков заранее знает, что проиграет.

Штурм города — другое дело: там за спиной ворота, частокол и детинец, поэтому
равные силы должны оставаться за обороной, а чем крепче укрепления, тем
увереннее она держится.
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
    field_rate, _, _ = _stats(field=True, march_kind="intercept")
    wall_rate, _, _ = _stats(chastokol_level=0)
    assert wall_rate < field_rate, f"у стен оборона должна держаться крепче поля: {wall_rate:.0%} vs {field_rate:.0%}"
    assert wall_rate <= 0.35, f"равный штурм должен оставаться за обороной, а не {wall_rate:.0%}"
    print(f"2. равный штурм без стен: побед атакующего {wall_rate:.0%} против {field_rate:.0%} в поле: OK")


def test_fortifications_matter():
    none_rate, _, lost_d_none = _stats(chastokol_level=0)
    mid_rate, _, lost_d_mid = _stats(chastokol_level=3)
    strong_rate, _, lost_d_strong = _stats(chastokol_level=5, def_detinets=5)
    assert mid_rate <= none_rate, f"частокол должен помогать: {mid_rate:.0%} vs {none_rate:.0%}"
    assert strong_rate <= mid_rate, f"детинец с частоколом должны помогать сильнее: {strong_rate:.0%} vs {mid_rate:.0%}"
    # Оборона за стенами гибнет меньше: сила укреплений видна и в потерях.
    assert lost_d_strong < lost_d_none, (lost_d_strong, lost_d_none)
    print(f"3. укрепления: без стен {none_rate:.0%} · частокол 3 {mid_rate:.0%} · "
          f"частокол 5 + детинец 5 {strong_rate:.0%}; потери обороны "
          f"{lost_d_none:.1%} → {lost_d_strong:.1%}: OK")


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
print("\nПроверки полевого боя и штурма пройдены.")
