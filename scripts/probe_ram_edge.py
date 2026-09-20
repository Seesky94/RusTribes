# -*- coding: utf-8 -*-
"""Зонд: перевес в осаде — по боевой мощи ратей против счёта воинов.

Меряет не правила, а факт: катят ли таран рати, которые числом больше, а мощью
меньше, и что от этого делается со стеной. Прогон «до» — старое правило (счёт
живых воинов), «после» — нынешнее (`battle._ram_edge` по живой боевой мощи
обеих ратей); старую меру зонд подставляет сам и ничего в движке не переключает.

Запуск: python scripts/probe_ram_edge.py
"""
import random
import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from game import battle
from game.battle import _combat_count, _combat_weight, resolve_pvp, split_army
from game.wall import wall_defense_mult

SAMPLES = 40
GUILD = 4
# Пехота числом: 1215 копий против тяжёлой рати в 900 сабель, птиц и мечников.
# Воинов на треть больше, а мощи — меньше (живучесть 17.6 на копейщика против 25).
MASS = {"melee": 1215, "carrier": 300}
HEAVY = {"melee": 200, "cavalry": 400, "flying": 300, "carrier": 300,
         "healer": 20, "caster": 10}
# Рать умением: 950 конных, ловчих и мечников против тысячи копий. Воинов
# меньше, мощи больше (птица в осаде весит 30, копейщик — 17.6).
ELITE = {"melee": 400, "cavalry": 350, "flying": 200, "carrier": 300}
SPEAR = {"melee": 1000, "carrier": 300, "healer": 20, "caster": 10}
CASES = (("пехота числом", MASS, HEAVY), ("рать умением", ELITE, SPEAR))
MIRROR = {"melee": 400, "ranged": 150, "cavalry": 120, "flying": 40,
          "carrier": 200, "healer": 20, "caster": 10}


def _count_rule(a, d, atk_power, def_power, initial_a, initial_d):
    """Как считался перевес до этой правки: по счёту живых воинов."""
    return _combat_count(a) / max(1, _combat_count(d))


def _fight(atk, deff, seed, wall, guild=GUILD, rule=None):
    random.seed(seed)
    combat, support = split_army(dict(atk))
    was = battle._ram_edge
    if rule is not None:
        battle._ram_edge = rule
    try:
        return resolve_pvp(combat, support, dict(deff), wall, march_kind="attack",
                           siege_train=True, siege_ram=guild)
    finally:
        battle._ram_edge = was


def _stats(atk, deff, wall, rule):
    wins = breaches = rams = 0
    rounds = []
    for seed in range(SAMPLES):
        report = _fight(atk, deff, seed, wall, rule=rule)
        wins += 1 if report["won"] else 0
        wall_state = report.get("wall") or {}
        rams += 1 if (wall_state.get("ram") or {}).get("used") else 0
        found = wall_state.get("breach_round")
        if found:
            breaches += 1
            rounds.append(found)
    return {"win": wins / SAMPLES, "breach": breaches / SAMPLES, "ram": rams / SAMPLES,
            "round": (statistics.mean(rounds) if rounds else None)}


def _cell(stat):
    round_no = "—" if stat["round"] is None else "{:.0f}-й".format(stat["round"])
    return "{:.0%} · победа {:.0%} · таран {:.0%} · {}".format(
        stat["breach"], stat["win"], stat["ram"], round_no)


def _ratio(atk, deff, wall):
    """Перевес, каким его видит движок: по живой мощи ратей, без множителя стены."""
    from game.estates import attack_measure
    from game.raids import defense_power
    combat_a, _ = split_army(dict(atk))
    combat_d, _ = split_army(dict(deff))
    power_d = defense_power(combat_d, wall) / wall_defense_mult(wall)
    return battle._ram_edge(combat_a, combat_d, attack_measure(combat_a),
                            power_d, combat_a, combat_d)


def main():
    print("Прогонов на точку: {} · гильдия ур.{} · с осадным обозом\n".format(SAMPLES, GUILD))
    print("== Кто берёт таран в руки (стена ур.6) ==")
    for name, atk, deff in CASES:
        ratio = _ratio(atk, deff, 6)
        men = _combat_count(atk) / max(1, _combat_count(deff))
        print("  {:<14} воинов ×{:.2f} · живучести ×{:.2f} · мощи ×{:.2f} — {}".format(
            name, men, _combat_weight(atk) / max(1.0, _combat_weight(deff)), ratio,
            "по счёту воинов таран был бы, по мощи — нет" if men > ratio
            else "по счёту воинов тарана не было, по мощи — есть"))

    print("\n== Порог взятия стены: «до» (счёт воинов) / «после» (боевая мощь) ==")
    for name, atk, deff in CASES:
        print("  {}".format(name))
        for wall in (2, 4, 6, 8):
            before = _stats(atk, deff, wall, _count_rule)
            after = _stats(atk, deff, wall, None)
            print("    стена {:>2} · до {} · после {}".format(
                wall, _cell(before), _cell(after)))

    print("\n== Зеркальные рати: порог не сдвинут ==")
    for scale, label in ((1.0, "равенство"), (1.5, "×1.5"), (2.0, "×2.0")):
        atk = {code: int(count * scale) for code, count in MIRROR.items()}
        for wall in (6, 10):
            before = _stats(atk, MIRROR, wall, _count_rule)
            after = _stats(atk, MIRROR, wall, None)
            print("  {:<9} стена {:>2} · до {} · после {}".format(
                label, wall, _cell(before), _cell(after)))


main()
