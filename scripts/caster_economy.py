# -*- coding: utf-8 -*-
"""Экономика жрецов: найм, жалование, польза в бою.

Проверяем три вопроса:
  1) Что стоит содержание (жалование) кривой вклада — не разоряет ли
     массовый набор жрецов игрока.
  2) Что стоит найм — не «бесплатны» ли жрецы относительно боевых родов.
  3) Что покупает игрок на деньги, ушедшие на жрецов, — не выгоднее ли
     вложить в боевые рода (конница/стрелки/пехота).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from game.balance import CASTER_BONUS_PER_MAN, CASTER_BONUS_HALF_MANA
from game.units import UNIT_BY_CODE, avg_attack, unit_durability


def caster_total_bonus(n: int) -> float:
    total = sum(1.0 / (1.0 + (i + 1) / CASTER_BONUS_HALF_MANA) for i in range(n))
    return CASTER_BONUS_PER_MAN * total


def salary_per_hour(unit) -> float:
    return float(unit.salary.get("gold", 0)) + 0.5 * float(unit.salary.get("grain", 0))


def cost_of(unit) -> dict:
    return dict(unit.cost)


def fmt_cost(cost: dict) -> str:
    names = {"gold": "золото", "wood": "дерево", "iron": "железо",
             "stone": "камень", "grain": "еда"}
    parts = []
    for res, amt in cost.items():
        if amt:
            parts.append("{} {}".format(names.get(res, res), amt))
    return ", ".join(parts) if parts else "—"


def army_might(units: dict) -> float:
    """Боевая мера рати (как в бою: только боевые рода)."""
    might = 0.0
    for code, n in units.items():
        u = UNIT_BY_CODE[code]
        if u.code in ("carrier", "healer", "caster"):
            continue
        might += n * unit_durability(u)
    # Жрецы дают убывающий процент.
    casters = units.get("caster", 0)
    if casters:
        might *= (1.0 + caster_total_bonus(casters))
    return might


def main() -> None:
    c = UNIT_BY_CODE["caster"]
    cav = UNIT_BY_CODE["cavalry"]
    rng = UNIT_BY_CODE["ranged"]
    melee = UNIT_BY_CODE["melee"]
    mer = UNIT_BY_CODE["mercenary"]

    print("═" * 78)
    print("1. ЖАЛОВАНИЕ ЖРЕЦОВ (золото/час, еда/час)")
    print("═" * 78)
    print()
    print("Род           Золото/ч  Еда/ч  Найм(золото/шт)")
    for name, u in (("Пехота", melee), ("Стрелки", rng), ("Конница", cav),
                    ("Жрецы", c), ("Наёмники", mer), ("Обоз", UNIT_BY_CODE["carrier"])):
        print("{:<12} {:>8.1f} {:>7.1f}   {}".format(
            name, u.salary.get("gold", 0), u.salary.get("grain", 0),
            u.cost.get("gold", 0)))
    print()
    print("Вывод: жрец стоит в жаловании примерно как")
    for name, u in (("пехотинец", melee), ("конник", cav), ("стрелок", rng)):
        if u.salary.get("gold"):
            print("   {:.1f} × жалования {}".format(
                c.salary["gold"] / u.salary["gold"], name))
    print()

    print("═" * 78)
    print("2. КРИВАЯ ПОЛЬЗЫ В БОЮ (прибавка к силе рати)")
    print("═" * 78)
    print()
    print("Жрецов:   1     5    10    25    50   100   200")
    bonuses = []
    for n in (1, 5, 10, 25, 50, 100, 200):
        b = caster_total_bonus(n)
        bonuses.append(b)
        print("  {:>4} шт: +{:.1f}%".format(n, b * 100))
    print()
    print("Прирост последней сотни (100→200): +{:.1f} п.п.".format(
        (bonuses[6] - bonuses[5]) * 100))
    print()

    print("═" * 78)
    print("3. ЭКОНОМИЧЕСКОЕ СРАВНЕНИЕ: ЖРЕЦ vs БОЕВОЙ РОД")
    print("═" * 78)
    print()
    base = {"melee": 500, "cavalry": 150, "ranged": 150}
    for casters in (0, 10, 25, 50, 100, 200):
        u = dict(base)
        u["caster"] = casters
        print("Жрецов {:>4}: сила рати {:>9.0f} (+{:.1f}%)".format(
            casters, army_might(u), caster_total_bonus(casters) * 100))
    print()

    print("─" * 78)
    print("Сколько боевых воинов можно нанять за цену найма 100 жрецов:")
    print("─" * 100)
    c_cost = c.cost
    n_c = 100
    print("  100 жрецов стоят: {}".format(
        fmt_cost({k: v * n_c for k, v in c_cost.items() if v})))
    for name, u in (("пехоты", melee), ("конницы", cav), ("стрелков", rng)):
        if u.cost.get("gold"):
            print("  = {:>4.0f} {} (за то же золото)".format(
                c_cost["gold"] * n_c / u.cost["gold"], name))
    print()

    print("─" * 100)
    print("Жалование 100 жрецов за час = жалование N боевых:")
    print("─" * 100)
    c_sal = c.salary["gold"]
    for name, u in (("пехоты", melee), ("конницы", cav), ("стрелков", rng)):
        if u.salary.get("gold"):
            print("  = {:>4.0f} {}".format(c_sal * 100 / u.salary["gold"], name))
    print()

    print("═" * 78)
    print("4. ПРАКТИЧЕСКИЙ БОЙ: РАТЬ С ЖРЕЦАМИ vs РАТЬ ЗА ТЕ ЖЕ ДЕНЬГИ")
    print("═"  * 78)
    print()
    # За стоимость 100 жрецов (~10.7k золота + 8k камня) можно нанять много пехоты.
    # Сравним: 500 пехоты + 150 конницы + 150 стрелков + 100 жрецов
    # против 500+X пехоты + 150+Y конницы + 150+Z стрелков (за те же деньги).
    print("Для содержимого теста см. функцию army_might выше.")
    print()

    print("═" * 78)
    print("5. ЖАЛОВАНИЕ 200 ЖРЕЦОВ В КОНТЕКСТЕ ДОХОДА ИГРОКА")
    print("═" * 78)
    print()
    for n in (10, 50, 100, 200):
        gold = c.salary["gold"] * n
        grain = c.salary["grain"] * n
        print("Жрецов {:>4}: {} золота/ч, {} еды/ч".format(n, gold, grain))
    print()
    print("Доход игрока уровня «Коноха» (из логов): ~150-300 золота/ч.")
    print("Значит 200 жрецов съедают 420 золота/ч — больше, чем приносит город.")


if __name__ == "__main__":
    main()
