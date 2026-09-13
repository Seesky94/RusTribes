# -*- coding: utf-8 -*-
"""Боевой баланс на живых армиях сервера — с усилениями игроков.

Берём настоящие армии из базы, считаем их силу той же мерой, что и в бою, и
прогоняем показательные пары: поле и штурм города, перевес и равенство.

Каждый игрок входит в бой со всем, что у него есть: науки, артефакты, знамёна,
Двор волхвов и витязи. Второй столбец побед показывает, чем бой закончился бы
без артефактов, знамён и волхвов — чтобы было видно, сколько даёт снаряжение.

Запуск:  PYTHONIOENCODING=utf-8 python scripts/balance_live_report.py [--n 60]
"""
import argparse
import asyncio
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from game.artefacts import artefact_bonuses
from game.banners import banner_effects
from game.battle import resolve_pvp, split_army
from game.buildings import volkhvy_buffs
from game.estates import attack_measure
from game.raids import defense_power

SAMPLES = 60


def _walls(levels: dict) -> tuple[int, int]:
    return (levels.get("chastokol", {}).get("level", 0),
            levels.get("detinets", {}).get("level", 0))


def _fight(atk: dict, deff: dict, atk_kw: dict, def_kw: dict, field: bool,
           samples: int, bare: bool) -> dict:
    """Прогон пары. bare=True — без артефактов, знамён и волхвов."""
    if bare:
        atk_kw = {k: v for k, v in atk_kw.items()
                  if k not in ("atk_art_attack", "atk_art_carry", "atk_banner_mult", "atk_buffs")}
        def_kw = {k: v for k, v in def_kw.items()
                  if k not in ("def_art_defense", "def_banner_mult", "def_buffs")}
    walls = def_kw.pop("__walls", (0, 0))
    chastokol = 0 if field else walls[0]
    wins = 0
    lost_a = lost_d = 0
    rounds = 0
    for seed in range(samples):
        random.seed(seed * 7919 + 13)
        combat, support = split_army(dict(atk))
        report = resolve_pvp(combat, support, dict(deff), chastokol,
                             march_kind="intercept" if field else "attack",
                             field=field, **def_kw, **atk_kw)
        wins += 1 if report["won"] else 0
        lost_a += sum(report["losses_a"].values())
        lost_d += sum(report["losses_d"].values())
        rounds += report["rounds"]
    ta, td = max(1, sum(atk.values())), max(1, sum(deff.values()))
    return {"rate": wins / samples, "share_a": lost_a / samples / ta,
            "share_d": lost_d / samples / td, "rounds": rounds / samples}


async def _load():
    import db
    from game import heroes as hero_mod
    players = []
    for p in await db.get_all_players():
        vid = p["vk_id"]
        army = await db.get_army(vid)
        if not army or sum(army.values()) < 200:
            continue
        army = {c: n for c, n in army.items() if n > 0}
        learned = await db.get_sciences(vid)
        levels = await db.get_levels(vid)
        arts = artefact_bonuses(await db.get_artefacts(vid))
        banners = banner_effects(await db.get_banners(vid))
        vol = volkhvy_buffs(levels.get("dvor_volkhvov", {}).get("level", 0))
        heroes = await db.get_heroes(vid)
        hero_home = [h for h in heroes if h["state"] == "home" and not h["dead"]
                     and not ((h.get("wounded_until") or 0) > 0)]
        walls = _walls(levels)
        players.append({
            "vk": vid,
            "name": p.get("name") or str(vid),
            "army": army,
            "total": sum(army.values()),
            "learned": learned,
            "walls": walls,
            "arts": arts,
            "banners": banners,
            "vol": vol,
            "measure": attack_measure(army, learned, artefact_attack=arts["attack"],
                                      banner_attack=banners["attack"],
                                      hero_mult=hero_mod.attack_mult(heroes)),
            "defense": defense_power(army, walls[0], artefact_defense=arts["defense"],
                                     detinets_level=walls[1], learned=learned,
                                     banner_defense=banners["defense"],
                                     hero_mult=hero_mod.defense_mult(hero_home)),
            "atk_kw": {
                "atk_learned": learned,
                "atk_art_attack": arts["attack"], "atk_art_carry": arts["carry"],
                "atk_banner_mult": banners["attack"],
                "atk_buffs": {"attack": vol["attack"], "health": vol["health"]},
                **hero_mod.pvp_kwargs(heroes),
            },
            "def_kw": {
                "def_learned": learned,
                "def_art_defense": arts["defense"],
                "def_banner_mult": banners["defense"],
                "def_buffs": {"health": vol["health"], "armor": vol["armor"]},
                "def_detinets": walls[1],
                "__walls": walls,
                **hero_mod.def_kwargs(hero_home),
            },
        })
    players.sort(key=lambda x: -x["measure"])
    return players


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--n", type=int, default=SAMPLES)
    args = parser.parse_args()
    n = args.n

    players = await _load()
    print("Живые рати сервера (топ-12 по силе, уже с усилениями):")
    for p in players[:12]:
        print("  {:<14} vk{:<12} войск {:>6} · атака {:>8} · оборона {:>8} · стены {}/{} · "
              "арт а/з {:.2f}/{:.2f} · зн а/з {:.2f}/{:.2f}".format(
                  p["name"][:14], p["vk"], p["total"], round(p["measure"]), round(p["defense"]),
                  p["walls"][0], p["walls"][1], p["arts"]["attack"], p["arts"]["defense"],
                  p["banners"]["attack"], p["banners"]["defense"]))
    if len(players) < 2:
        print("Мало игроков с войском — нечего сравнивать.")
        return

    top, second = players[0], players[1]
    others = players[2:]
    mid = others[len(others) // 2] if others else second
    weak = players[-1]

    pairs = [
        ("Зеркало топа · поле", top, top, True),
        ("Зеркало топа · штурм", top, top, False),
        ("Топ → второй · штурм", top, second, False),
        ("Второй → топ · штурм", second, top, False),
        ("Топ → средний · поле", top, mid, True),
        ("Средний → топ · поле", mid, top, True),
        ("Топ → слабейший · штурм", top, weak, False),
        ("Слабейший → топ · штурм", weak, top, False),
        ("Зеркало середины · поле", mid, mid, True),
        ("Средний → слабейший · поле", mid, weak, True),
    ]

    print("\nПрогонов на пару: {}   (силы: атака против обороны; у поля стены не считаются)".format(n))
    print("-" * 108)
    print("{:<26} {:>9} {:>9} {:>9} {:>16} {:>8}".format(
        "Пара", "Силы", "Побед", "Без снаряж.", "Потери атаки/обороны", "Ходов"))
    print("-" * 108)
    for title, atk, deff, field in pairs:
        r = _fight(atk["army"], deff["army"], atk["atk_kw"], dict(deff["def_kw"]), field, n, False)
        bare = _fight(atk["army"], deff["army"], atk["atk_kw"], dict(deff["def_kw"]), field, n, True)
        use_walls = (0, 0) if field else deff["walls"]
        # В поле не считаются только стены: кольчуга и знамя — личные усиления
        # защитника, они работают и в чистом поле.
        ratio = (attack_measure(atk["army"], atk["learned"],
                                artefact_attack=atk["arts"]["attack"],
                                banner_attack=atk["banners"]["attack"]) /
                 max(1.0, defense_power(deff["army"], use_walls[0],
                                        artefact_defense=deff["arts"]["defense"],
                                        learned=deff["learned"],
                                        detinets_level=use_walls[1],
                                        banner_defense=deff["banners"]["defense"])))
        print("{:<26} {:>8.2f}x {:>8.0%} {:>8.0%}   {:>6.1f}% / {:>5.1f}% {:>8.1f}".format(
            title, ratio, r["rate"], bare["rate"], r["share_a"] * 100, r["share_d"] * 100,
            r["rounds"]))
    print("-" * 108)
    print("«Без снаряж.» — тот же бой без артефактов, знамён и Двора волхвов (науки остаются).")

    # Сетка перевеса: та же рать масштабом. Если шанс победить не растёт вместе
    # с перевесом — исход решает не сила, а случайность в концовке боя.
    top_army = top["army"]
    walls = top["walls"]

    def scaled(army, k):
        return {c: max(0, round(n * k)) for c, n in army.items()}

    print("\nСетка перевеса — атакующий той же ратью (масштаб k), защитник: {}".format(top["name"][:16]))
    print("{:>6} {:>10} {:>8} {:>8}".format("k", "силы", "поле", "штурм"))
    for k in (0.8, 1.0, 1.1, 1.25, 1.5, 2.0):
        atk = scaled(top_army, k)
        ratio = (attack_measure(atk, top["learned"], artefact_attack=top["arts"]["attack"],
                                banner_attack=top["banners"]["attack"]) /
                 max(1.0, defense_power(top_army, walls[0], artefact_defense=top["arts"]["defense"],
                                        learned=top["learned"], detinets_level=walls[1],
                                        banner_defense=top["banners"]["defense"])))
        fw = _fight(atk, top_army, top["atk_kw"], dict(top["def_kw"]), True, n, False)
        sw = _fight(atk, top_army, top["atk_kw"], dict(top["def_kw"]), False, n, False)
        print("{:>6.2f} {:>9.2f}x {:>7.0%} {:>7.0%}".format(k, ratio, fw["rate"], sw["rate"]))

    print("\nЕсли шанс победить не растёт вместе с перевесом (провал в середине) — исход")
    print("решает не сила рати, а случайность в концовке боя.")


asyncio.run(main())
