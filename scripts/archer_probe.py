# -*- coding: utf-8 -*-
"""Стенд для настройки лучников: фазы боя, их вклад и сторожевые гарантии.

Запуск:
    python scripts/archer_probe.py                 # текущий множитель
    python scripts/archer_probe.py 0.06 0.10 0.14  # подбор множителя силы залпа

Скрипт ничего не меняет в игре: он гоняет движок и печатает числа, по которым
видно, стал ли залп «основным уроном рати» в начале боя и не перевернул ли он
исходы сражений.
"""
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import game.battle as B
from game.units import UNIT_BY_CODE


def _army(**kw):
    return {k: v for k, v in kw.items() if v}


def _power(army):
    return B._combat_weight(army)


def _fight(atk, deff, seed=7, field=True, rounds=None):
    random.seed(seed)
    atk_combat = {k: v for k, v in atk.items() if k in B.COMBAT_SLOTS}
    atk_support = {k: v for k, v in atk.items() if k not in B.COMBAT_SLOTS}
    deff_combat = {k: v for k, v in deff.items() if k in B.COMBAT_SLOTS}
    deff_support = {k: v for k, v in deff.items() if k not in B.COMBAT_SLOTS}
    return B._battle_engine(
        atk_combat, deff_combat, _power(atk_combat), _power(deff_combat),
        rounds or B.MAX_ROUNDS, "поход", atk_support,
        def_support=deff_support, field=field)


def _kills(t):
    """Сколько воинов потеряла каждая сторона за весь бой."""
    lost_a = sum(sum(r["sector_losses_a"].values()) for r in t["turns"]) \
        + sum((t.get("pre_loss_a") or {}).values())
    lost_d = sum(sum(r["sector_losses_d"].values()) for r in t["turns"]) \
        + sum((t.get("pre_loss_d") or {}).values())
    return lost_a, lost_d


def trace_phases():
    print("== Фазы боя (множитель залпа по фазам) ==")
    atk = _army(melee=400, ranged=200, cavalry=100)
    t = _fight(atk, dict(atk), rounds=8)
    for row in t["turns"][:8]:
        print("  ход {:>2} · {:<13} · дистанция {:>3}".format(
            row["turn"], row["phase"], row["distance"]))
    print("  множители: дистанция 1.00 · сближение {:.2f} · свалка {:.2f}".format(
        B.RANGED_SHOT_CLOSING_MULT, B.RANGED_SHOT_COLLISION_MULT))


def archer_share():
    """Доля убитых врага, которую выбили именно лучники."""
    atk = _army(melee=400, ranged=200, cavalry=100)
    t = _fight(atk, dict(atk), seed=7)
    lost_a, lost_d = _kills(t)
    kills_a = sum(t["shot_kills_a"].values())
    kills_d = sum(t["shot_kills_d"].values())
    print("  в равном бою (700 на 700) лучники выбили: "
          "наши {} из {} ({:.0f}%), врага {} из {} ({:.0f}%)".format(
              kills_a, lost_d, 100 * kills_a / max(1, lost_d),
              kills_d, lost_a, 100 * kills_d / max(1, lost_a)))
    print("  по фазам: наши {} · вражьи {}".format(
        dict(t["shot_kills_a"]), dict(t["shot_kills_d"])))


def guard_strong_wins():
    """Гарантия: рать вдвое сильнее без лучников обязана побеждать."""
    strong = _army(melee=900, cavalry=300)
    weak = _army(melee=150, ranged=450)
    wins = sum(1 for seed in range(20)
               if _fight(strong, weak, seed=seed)["winner_a"])
    print("  перевес {:.1f}x без лучников против 450 лучников: побед {}/20".format(
        _power(strong) / _power(weak), wins))
    return wins


def archer_edge():
    """Равные по силе: лучники — козырь, но не приговор."""
    with_arrows = _army(melee=300, ranged=300)
    no_arrows = _army(melee=700)
    wins = sum(1 for seed in range(20)
               if _fight(with_arrows, no_arrows, seed=seed)["winner_a"])
    print("  равные по силе: с лучниками против чистого строя — {}/20".format(wins))
    return wins


def mirror_fair():
    mirror = _army(melee=400, ranged=200, cavalry=100)
    wins = sum(1 for seed in range(40)
               if _fight(mirror, mirror, seed=seed)["winner_a"])
    print("  зеркало (норма ~20/40): {}/40".format(wins))
    return wins


def matchups():
    """Характерные составы: кто кого — с учётом счётчиков родов."""
    print("  характерные бои (побед атакующего из 20):")
    cases = (
        ("равные силы: 600 мечей → 300 мечей + 300 лучников",
         _army(melee=600), _army(melee=300, ranged=300)),
        ("равные силы: 700 мечей → 700 лучников без строя",
         _army(melee=700), _army(ranged=700)),
        ("счётчик: 400 конницы → 700 лучников",
         _army(cavalry=400), _army(ranged=700)),
        ("счётчик: 300 конницы → 300 пехоты + 300 лучников",
         _army(cavalry=300), _army(melee=300, ranged=300)),
        ("смешанный: 400 мечей + 200 конницы → 300 мечей + 300 лучников",
         _army(melee=400, cavalry=200), _army(melee=300, ranged=300)),
        ("перевес 2.2x без лучников → 150 мечей + 450 лучников",
         _army(melee=900, cavalry=300), _army(melee=150, ranged=450)),
    )
    for title, atk, deff in cases:
        wins = sum(1 for seed in range(20)
                   if _fight(atk, deff, seed=seed)["winner_a"])
        print("    {:<58} {:>2}/20".format(title, wins))


def caster_scale():
    print("== Жрецы: прибавка к силе рати ==")
    for n in (0, 1, 10, 25, 50, 100, 200):
        print("  {:>3} жрецов → +{:.1f}% силы".format(n, 100 * B.caster_bonus_for(n)))


def main():
    coefs = [float(a) for a in sys.argv[1:]] or [getattr(B, "RANGED_SHOT_COEF", 0.0)]
    print("атака стрелка = {:.0f}, урон одного лучника за полный ход = "
          "атака × множитель\n".format(sum(UNIT_BY_CODE["ranged"].attack) / 2))
    trace_phases()
    for c in coefs:
        B.RANGED_SHOT_COEF = c
        print("\n== множитель {:.3f} (урон лучника {:.2f}/ход) ==".format(
            c, sum(UNIT_BY_CODE["ranged"].attack) / 2 * c))
        archer_share()
        guard_strong_wins()
        archer_edge()
        mirror_fair()
        matchups()
    print()
    caster_scale()


if __name__ == "__main__":
    main()
