# -*- coding: utf-8 -*-
"""Разбор приступа: из чего складывается работа сапёров у стены.

Живой бой 21.09 («Поход» на «Шчучыншчыну» без осадного обоза) снял со стены
X уровня 35 прочности из 5362 — то есть почти ничего. Здесь те же рати
гоняются движком, и видно, сколько прочности снимал каждый ход и чего
не хватило.

Рати — из того боя: остатки рати атакующего лежали в походе, потери печатал
отчёт, оборона — рать «Шчучыншчыны» вместе с гарнизонами подмоги на её клетке
(снимок живой базы на момент боя). Силы сторон сведены с отчётом множителями:
у атакующего свои науки и знамя давали 154016 против «голых» войск, у обороны
её усиления — 339067. Стена X уровня с наукой владельца «Крепостное дело».

Запуск: python scripts/probe_wall_sap.py
"""
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from game import battle as B
from game.balance import (SIEGE_CREW_BONUS, WALL_EDGE_CAP, WALL_EDGE_FLOOR,
                          WALL_EDGE_SPAN, WALL_SAP_CLOSING_SHARE, WALL_SAP_PER_MAN,
                          WALL_TRAIN_MULT)
from game.wall import wall_hp, wall_title

CITY = "Шчучыншчына"
WALL_LEVEL = 10
WALL_LEARNED = {"krepostnoe"}
# Отчёт того боя: наши силы и оборона врага (⚔ строка отчёта).
REPORT_POWER_A, REPORT_POWER_D = 154016, 339067
# Рать атакующего на начало боя: остатки похода (4144) + потери отчёта (2094).
ATTACKER = {"melee": 2106, "ranged": 879, "cavalry": 950, "flying": 129,
            "carrier": 2098, "healer": 72, "caster": 6}
# Оборона: рать города плюс два гарнизона подмоги на его клетке.
DEFENDER = {"melee": 2540, "cavalry": 862, "ranged": 512, "flying": 634,
            "caster": 90, "healer": 170, "carrier": 3936}
SAMPLES = 8


def _fight(seed, kind, train=False, ram=0, mult=1.0, extra=(1.0, 0.0),
           level=None, defender=None):
    """Бой тем же расчётом, что в игре, с силами, сведёнными с отчётом."""
    random.seed(seed)
    army = {c: int(round(n * mult)) for c, n in ATTACKER.items() if n}
    combat, support = B.split_army(army)
    return B.resolve_pvp(combat, support, dict(defender or DEFENDER),
                         WALL_LEVEL if level is None else level,
                         def_learned=WALL_LEARNED, march_kind=kind,
                         siege_train=train, siege_ram=ram,
                         atk_power_mult=extra[0], def_extra_power=extra[1])


def _extra_power():
    """Множитель атакующего и добавка обороны: без них силы не сходятся с отчётом."""
    raw = _fight(0, "attack")
    return REPORT_POWER_A / max(1e-6, raw["power_a"]), REPORT_POWER_D - raw["power_d"]


def _sap_per_round(mult=1.0, train=False, ram_level=0, phase="свалка"):
    """Сколько прочности снимает один ход работы — по формуле движка."""
    army = {c: int(round(n * mult)) for c, n in ATTACKER.items() if n}
    combat = {c: n for c, n in army.items() if c not in ("carrier", "healer", "caster")}
    sap = combat.get("melee", 0) * WALL_SAP_PER_MAN
    if phase == "сближение":
        sap *= WALL_SAP_CLOSING_SHARE
    train_mult = 1.0
    if train:
        crew = B.siege_crew_share(army)
        train_mult = 1.0 + (WALL_TRAIN_MULT * (1.0 + SIEGE_CREW_BONUS * crew) - 1.0)
    ram_mult = 1.0
    if train and ram_level:
        from game.ram import ram_mult as ram_multiplier
        ram_mult = ram_multiplier(ram_level, 1.0)
    count_a, count_d = B._combat_count(combat), B._combat_count(DEFENDER)
    edge = max(WALL_EDGE_FLOOR,
               min(WALL_EDGE_CAP, (count_a / max(1, count_d) - 1.0) * WALL_EDGE_SPAN))
    return {"melee": combat.get("melee", 0), "sap": sap, "train": train_mult,
            "ram": ram_mult, "edge": edge,
            "total": sap * train_mult * ram_mult * edge,
            "counts": (count_a, count_d)}


def main():
    extra = _extra_power()
    base = _fight(0, "attack")
    print("ЭТОТ БОЙ — ЧИСЛАМИ ОТЧЁТА")
    print("  {:<12} {} воинов · в строю {}".format(
        CITY, sum(ATTACKER.values()), B._combat_count(ATTACKER)))
    print("  {:<12} {} воинов · в строю {} · {}".format(
        "оборона", sum(DEFENDER.values()), B._combat_count(DEFENDER),
        wall_title(WALL_LEVEL)))
    print("  стена: прочность {} (с «Крепостным делом» владельца)".format(
        wall_hp(WALL_LEVEL, WALL_LEARNED)))
    print("  силы: наши {} · оборона врага {} — у врага в {:.2f} раза больше".format(
        round(REPORT_POWER_A), round(REPORT_POWER_D), REPORT_POWER_D / REPORT_POWER_A))
    print("  строя: наш {} · вражий {} — перевес сапёров ×{:.2f}".format(
        B._combat_count(ATTACKER), B._combat_count(DEFENDER),
        B._combat_count(ATTACKER) / B._combat_count(DEFENDER)))
    print()

    print("РАБОТА САПЁРОВ ЗА ХОД (формула движка)")
    for label, train, ram in (("поход, одни топоры", False, 0),
                              ("сбор, обоз", True, 0),
                              ("сбор, обоз и таран III", True, 3)):
        r = _sap_per_round(train=train, ram_level=ram)
        print("  {:<24} пехота {} · топоры {:.0f} × обоз {:.2f} × таран {:.2f}"
              " × перевес {:.2f} = {:.1f} за ход".format(
                  label, r["melee"], r["sap"], r["train"], r["ram"], r["edge"],
                  r["total"]))
    print("  в сближении топоры идут вполсилы (×{}), а «Зубцы» ещё и гложут обоз".format(
        WALL_SAP_CLOSING_SHARE))
    print()

    print("БОИ ДВИЖКОМ — те же рати ({} прогонов на вид)".format(SAMPLES))
    # Обоз и таран — базовая механика «Похода» (снаряд задаёт вид похода,
    # см. MARCH_TYPES); у грабежа, рабов и налёта его нет, сбор возит его сам.
    for label, kind, train, ram in (("грабёж, одни топоры", "rob", False, 0),
                                    ("Поход, обоз", "attack", True, 0),
                                    ("Поход, обоз и таран III", "attack", True, 3)):
        rows = [_fight(seed, kind, train, ram, extra=extra) for seed in range(SAMPLES)]
        taken = [r["wall"]["hp"] - r["wall"]["hp_left"] for r in rows]
        breached = sum(1 for r in rows if r["wall"]["breached"])
        won = sum(1 for r in rows if r["won"])
        print("  {:<20} снято со стены {:.0f}–{:.0f} из {} · проломов {} из {}"
              " · побед {} из {}".format(
                  label, min(taken), max(taken), rows[0]["wall"]["hp"],
                  breached, SAMPLES, won, SAMPLES))
    print()

    print("ЧТО ДАЁТ ПЕРЕВЕС — рати × множитель, обоз и таран III")
    for mult in (1.0, 1.5, 2.0, 2.5, 3.0):
        rows = [_fight(seed, "attack", True, 3, mult, extra) for seed in range(SAMPLES)]
        breached = sum(1 for r in rows if r["wall"]["breached"])
        won = sum(1 for r in rows if r["won"])
        ram_used = sum(1 for r in rows if (r["wall"].get("ram") or {}).get("used"))
        r = _sap_per_round(mult, train=True, ram_level=3)
        print("  ×{:<4} рать {:<6} строя {:<6} сапёры {:<6.0f} за ход ·"
              " проломов {} из {} · побед {} из {} · таран в деле {}".format(
                  mult, sum(int(n * mult) for n in ATTACKER.values()), r["counts"][0],
                  r["total"], breached, SAMPLES, won, SAMPLES, ram_used))
    print()

    # «Поход» возит обоз и таран Осадной гильдии III ур.: порог взятия стены
    # задаёт перевес в силах — оборона здесь равна рати.
    print("ЧТО БЕРЁТ ПОХОД (обоз и таран III, равная оборона, {} прогонов)"
          .format(SAMPLES))
    print("  в клетке — проломов и побед из {}".format(SAMPLES))
    for level in (0, 1, 2, 3, 5, 7, 10):
        cells = []
        for mult in (1.0, 1.5, 2.0, 2.5, 3.0):
            army = {c: int(round(n * mult)) for c, n in ATTACKER.items() if n}
            rows = [_fight(seed, "attack", True, 3, mult,
                           level=level, defender=army) for seed in range(SAMPLES)]
            cells.append("{}·{}".format(
                sum(1 for r in rows if (r.get("wall") or {}).get("breached")),
                sum(1 for r in rows if r["won"])))
        title = wall_title(level)
        print("  {:<28} ×1.0 {}  ×1.5 {}  ×2.0 {}  ×2.5 {}  ×3.0 {}".format(
            title + (" ({} hp)".format(wall_hp(level, WALL_LEARNED)) if level else ""),
            *cells))


if __name__ == "__main__":
    main()
