# -*- coding: utf-8 -*-
"""Витрина карточек родов войск — ровно так, как их показывает бот.

Зачем: тексты карточек правятся часто, а посмотреть на них можно было только
в чате. Здесь все семь карточек идут подряд, вместе с умением, статами,
грузоподъёмностью, ценой и жалованием, — тем же сборщиком, что и в игре
(`screens.army.unit_stats_lines` / `carry_note`), поэтому витрина не может
разойтись с настоящей карточкой.

Запуск: python scripts/demo_unit_cards.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from game.units import UNITS, unit_cost
from screens.army import carry_note, unit_stats_lines
from screens.common import fmt_cost


def card(u, nation="polyane") -> list[str]:
    """Карточка рода — тот же порядок строк, что в `send_unit_card`."""
    lines = ["{}".format(u.title), u.desc]
    lines.extend(unit_stats_lines(u))
    carry = carry_note(u)
    if carry:
        lines.append(carry)
    if u.role:
        lines.append(u.role)
    if u.code == "mercenary":
        lines.append("⚠️ Наёмники — войско одного удара.")
    lines.append("Цена: {}".format(fmt_cost(unit_cost(u, nation))))
    lines.append("Жалование: {}".format(fmt_cost(u.salary)))
    return lines


if __name__ == "__main__":
    for u in UNITS:
        print("\n".join(card(u)))
        print("-" * 60)
