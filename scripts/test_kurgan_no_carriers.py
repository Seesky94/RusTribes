# -*- coding: utf-8 -*-
"""Обозники и экспедиции: без носильщиков добычу не унести.

Проверяет кейс из жалобы игрока: пехота есть, обозников нет — рекомендация
честно показывает малый обоз, карточка и отправка предупреждают о грузе,
а отряд из одних обозников не собирается вовсе.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from game.kurgans import TIERS, recommend_expedition_army, carry_capacity, resolve_expedition


def test_recommend_without_carriers_limits_carry():
    """Пехота есть, обозников нет: минимум бойцов идёт, груз = базовые 350."""
    rec = recommend_expedition_army({"melee": 262}, TIERS[1], 20000)
    assert rec == {"melee": 6}, rec
    assert carry_capacity(rec) == 350, carry_capacity(rec)


def test_recommend_no_combat_no_party():
    """Одни обозники курган не грабят: боевого войска нет — отряд пуст."""
    assert recommend_expedition_army({"carrier": 20}, TIERS[0], 20000) == {}


def test_recommend_with_carriers_unchanged():
    """Обычный случай не сломан: обоз под максимум добычи тира."""
    rec = recommend_expedition_army({"melee": 50, "carrier": 300}, TIERS[1], 20000)
    assert rec["carrier"] == 11, rec
    assert carry_capacity(rec) == 1670, carry_capacity(rec)


def test_loot_capped_by_carry_without_carriers():
    """Добыча реально ограничена обозом (база 350 + гарантированное золото)."""
    import random
    random.seed(7)
    army = {"melee": 6}
    worst = 0
    for _ in range(200):
        rep = resolve_expedition(TIERS[1], army, 99)
        total = sum(rep["resources"].values())
        # room вычитает золото как обычный ресурс; отдельно золото добавляется
        # только когда loot_res пуст — поэтому потолок ровно 350.
        assert total <= 351, (total, rep["resources"])
        worst = max(worst, total)
    assert worst > 0  # добыча всё же есть — просто маленькая


def test_card_warns_without_carriers():
    """Карточка кургана предупреждает, когда обозников нет."""
    from screens.map import kb_map_keyboard  # импорт модуля без VK-сообщений
    import ast, inspect
    from screens import map as map_mod
    src = inspect.getsource(map_mod)
    assert "Обозников нет" in src, "предупреждение в карточке потерялось"
    from screens import expeditions as exp_mod
    src_exp = inspect.getsource(exp_mod)
    assert "отряд унесёт не больше" in src_exp, "предупреждение при отправке потерялось"


if __name__ == "__main__":
    test_recommend_without_carriers_limits_carry()
    test_recommend_no_combat_no_party()
    test_recommend_with_carriers_unchanged()
    test_loot_capped_by_carry_without_carriers()
    test_card_warns_without_carriers()
    print("ТЕСТЫ ОБОЗНИКОВ: OK")
