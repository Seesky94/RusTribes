# -*- coding: utf-8 -*-
"""Фактические статы войска игрока — со всеми усилениями, как в бою.

Считает то же, что и боевой движок: науки, артефакты, знамёна, витязей,
Двор волхвов, жрецов и режим похода. Показывает по каждому роду базовые
статы, множители и во что превращается вклад одного воина в силу рати,
а также итоговую боевую меру нападения и обороны.

Запуск:
    PYTHONIOENCODING=utf-8 python scripts/unit_stats_report.py [город|vk_id]
По умолчанию — город «Тестилка».
"""
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import db
from game import heroes as hero_mod
from game.artefacts import artefact_bonuses
from game.banners import banner_effects
from game.battle import caster_bonus_for, carry_capacity, split_army
from game.balance import CHASTOKOL_DEFENSE_PER_LEVEL, DETINETS_DEFENSE_PER_LEVEL
from game.buildings import volkhvy_buffs
from game.military import march_type
from game.raids import defense_power
from game.sciences import (
    attack_multiplier, cavalry_attack_multiplier, defense_multiplier,
    health_multiplier,
)
from game.units import COMBAT_CODES, UNIT_BY_CODE, unit_durability

DEFAULT_TARGET = "Тестилка"
SEP = "─" * 74


def pct(mult: float) -> str:
    v = (mult - 1.0) * 100
    return "{}{:.1f}%".format("+" if v >= 0 else "−", abs(v))


async def find_player(target: str):
    for p in await db.get_all_players():
        if str(p["vk_id"]) == target or (p["city_name"] or "").lower() == target.lower():
            return p
    return None


async def collect(vk_id: int) -> dict:
    player = dict(await db.get_player(vk_id))
    army = {c: n for c, n in (await db.get_army(vk_id)).items() if n > 0}
    if not army:
        # get_army может вернуть пусто, если игрок только что создан.
        army = {}
    learned = set(await db.get_sciences(vk_id))
    levels = await db.get_levels(vk_id)
    arts = artefact_bonuses(await db.get_artefacts(vk_id))
    banners = banner_effects(await db.get_banners(vk_id))
    vol = volkhvy_buffs(levels.get("dvor_volkhvov", {}).get("level", 0))
    heroes = [h for h in await db.get_heroes(vk_id)
              if h["state"] == "home" and not h["dead"]
              and not ((h.get("wounded_until") or 0) > 0)]
    return {"player": player, "army": army, "learned": learned, "levels": levels,
            "arts": arts, "banners": banners, "vol": vol, "heroes": heroes}


def stats(d: dict) -> None:
    p = d["player"]
    army, learned = d["army"], d["learned"]
    arts, banners, vol = d["arts"], d["banners"], d["vol"]
    walls = d["levels"].get("chastokol", {}).get("level", 0)
    detinets = d["levels"].get("detinets", {}).get("level", 0)
    mt = march_type("attack")

    home_heroes = d["heroes"]
    atk_hero = hero_mod.attack_mult([h for h in home_heroes
                                     if hero_mod.hero_goes(hero_mod.HERO_BY_CODE[h["code"]], army)])
    def_hero = hero_mod.defense_mult(home_heroes)
    healer_n = army.get("healer", 0)
    caster_n = army.get("caster", 0)
    caster_b = caster_bonus_for(caster_n, hero_mod.caster_mult(home_heroes))

    combat, support = split_army(army)
    sci_atk = attack_multiplier(learned)
    sci_cav = cavalry_attack_multiplier(learned)
    sci_health = health_multiplier(learned)
    sci_def = defense_multiplier(learned)
    walls_mult = ((1 + CHASTOKOL_DEFENSE_PER_LEVEL * walls)
                  * (1 + DETINETS_DEFENSE_PER_LEVEL * detinets))

    print("Фактические статы «{}» ({}), vk{}".format(
        p["city_name"] or "—", p["name"], p["vk_id"]))
    print("Войско: {} всего · строй {} · тыл {}".format(
        sum(army.values()), sum(combat.values()), sum(support.values())))
    print(SEP)
    print("Усиления, действующие в бою:")
    print("  🏛 Наука: атака {} · конница {} · оборона {} · здоровье {}".format(
        pct(sci_atk), pct(sci_cav), pct(sci_def), pct(sci_health)))
    print("  🧿 Артефакты: атака {} · оборона {} · обоз {} · добыча {}".format(
        pct(arts["attack"]), pct(arts["defense"]), pct(arts["carry"]), pct(arts["prod"])))
    print("  🏳 Знамёна: атака {} · оборона {}".format(
        pct(banners["attack"]), pct(banners["defense"])))
    print("  🕯 Двор волхвов (ур. {}): атака {} · здоровье {} · броня +{}".format(
        d["levels"].get("dvor_volkhvov", {}).get("level", 0),
        pct(1 + vol["attack"]), pct(1 + vol["health"]), vol["armor"]))
    print("  ⚔ Витязи: атака по родам {} · оборона по родам {}".format(
        {k: pct(v) for k, v in atk_hero.items()} or "—",
        {k: pct(v) for k, v in def_hero.items()} or "—"))
    print("  🕯 Жрецы: {} → +{:.1f}% к силе рати".format(caster_n, caster_b * 100))
    print("  🚩 Режим похода: {} ×{:.2f}".format(mt.title, mt.attack_multiplier))
    print(SEP)

    # Общие множители, действующие на каждый род.
    atk_common = (sci_atk * sci_health * arts["attack"] * banners["attack"]
                  * (1 + vol["attack"]) * (1 + caster_b) * mt.attack_multiplier)
    def_common = (sci_health * walls_mult * sci_def * arts["defense"] * banners["defense"]
                  * (1 + vol["health"]))
    print("⚔ В нападении на каждый род: науки {} (+здоровье {}) · артефакты {} · "
          "знамёна {} · волхвы {} · жрецы {} · режим ×{:.2f}".format(
              pct(sci_atk), pct(sci_health), pct(arts["attack"]), pct(banners["attack"]),
              pct(1 + vol["attack"]), pct(1 + caster_b), mt.attack_multiplier))
    print("🛡 В обороне на каждый род: здоровье {} · стены ×{:.2f} · наука обороны {} · "
          "артефакты {} · знамёна {} · волхвы {}".format(
              pct(sci_health), walls_mult, pct(sci_def), pct(arts["defense"]),
              pct(banners["defense"]), pct(1 + vol["health"])))
    print(SEP)

    head = "{:<16} {:>7} {:>9} {:>9} {:>7} {:>7} {:>7} {:>10}"
    print(head.format("Род", "Всего", "атака", "факт.⚔", "здоров.", "факт.❤",
                      "броня", "мера/воин"))
    total_measure = 0.0
    for code, u in ((c, UNIT_BY_CODE[c]) for c in
                    ("melee", "cavalry", "ranged", "flying", "mercenary")):
        n = combat.get(code, 0)
        if n <= 0:
            continue
        base_atk = (sum(u.attack) / 2) if u.attack else 0.0
        atk_mult = atk_common * (sci_cav if code == "cavalry" else 1.0) * atk_hero.get(code, 1.0)
        measure_per = unit_durability(u) * atk_hero.get(code, 1.0) \
            * (sci_atk * (sci_cav if code == "cavalry" else 1.0)) * sci_health \
            * arts["attack"] * banners["attack"] * (1 + vol["attack"]) \
            * (1 + caster_b) * mt.attack_multiplier
        total_measure += measure_per * n
        print(head.format(
            "{}×{}".format(u.title, n), n, "{:.2f}".format(base_atk),
            "{:.2f}".format(base_atk * atk_mult), u.health,
            "{:.1f}".format(u.health * sci_health * (1 + vol["health"])),
            u.defense, "{:.1f}".format(measure_per)))
    for code, n in support.items():
        u = UNIT_BY_CODE.get(code)
        if u and n:
            print("{:<16} {:>7} {:>9} {:>9} {:>7} {:>7} {:>7} {:>10}".format(
                "{}×{} (тыл)".format(u.title, n), n, "—", "—", u.health, "—", u.defense, "—"))

    power_a = attack_measure_safe(combat, learned, arts, banners, atk_hero)
    power_a = power_a * mt.attack_multiplier * (1 + caster_b) \
        * (1 + vol["attack"]) * (1 + vol["health"])
    power_d = defense_power(combat, walls, artefact_defense=arts["defense"],
                            detinets_level=detinets, learned=learned,
                            hero_mult=def_hero)
    power_d *= banners["defense"]
    # Жрецы обороняющейся рати тоже благословляют её — как в resolve_pvp.
    power_d *= 1 + caster_bonus_for(support.get("caster", 0),
                                    hero_mod.caster_mult(home_heroes))
    # Броня волхвов — на каждого воина рати (тыл тоже в счёте), как в resolve_pvp.
    power_d = (power_d + vol["armor"] * max(0, sum(army.values()))) * (1 + vol["health"])
    print(SEP)
    print("⚔ Боевая мера нападения: {}".format(round(power_a)))
    print("🛡 Боевая мера обороны:  {}".format(round(power_d)))
    print("📦 Груз рати: {} (сумма по родам ×{:.2f} от артефактов)".format(
        carry_capacity(army, arts["carry"]), arts["carry"]))
    print("👥 Лечение: целители {} ×{:.2f}".format(
        healer_n, hero_mod.heal_mult(home_heroes)))


def attack_measure_safe(combat, learned, arts, banners, atk_hero):
    """Мера удара с реликвиями — знамя применяется снаружи, как в бою."""
    from game.estates import attack_measure
    return attack_measure(combat, learned, artefact_attack=arts["attack"],
                          hero_mult=atk_hero) * banners["attack"]


async def main():
    target = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_TARGET
    player = await find_player(target)
    if player is None:
        print("Игрок «{}» не найден.".format(target))
        return
    vk_id = player["vk_id"]
    d = await collect(vk_id)
    stats(d)


asyncio.run(main())
