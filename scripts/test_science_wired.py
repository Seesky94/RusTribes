# -*- coding: utf-8 -*-
"""Наука из таблицы должна работать, а не только числиться в списке.

Проверка ловит случай «науку добавили в SCIENCES, а эффект нигде не читается»:
игрок платит очки за строку в описании и не получает ничего (так было с
«Ясновидением»: текст обещал разброс втрое меньше, а числа давали вдвое).

Код науки обязан встретиться где-то ещё, кроме строки `Science("code", …)`:
либо в множителях `game/sciences.py`, либо в модуле, который эти множители
зовёт (бой, тик, походы, разведка).
"""
import io
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from game.sciences import SCIENCES

ROOTS = ("game", "screens")


def _in_line(code: str, line: str) -> bool:
    """Код науки в строке — прямо или как начало более общей строки.

    Ступени «Войсковой выучки» (`voysko1`…`voysko5`) в коде читаются одним
    признаком: `c.startswith("voysko")` — сам код в строке не встречается.
    """
    if code in line and "Science(" not in line:
        return True
    for length in range(4, len(code) + 1):
        if '"{}"'.format(code[:length]) in line:
            return True
    return False


def uses_outside_table(code: str) -> list:
    """Где код науки читается — кроме строки с её же определением."""
    found = []
    for root in ROOTS:
        for folder, _, files in os.walk(root):
            if "__pycache__" in folder:
                continue
            for name in files:
                if not name.endswith(".py"):
                    continue
                path = os.path.join(folder, name)
                try:
                    text = io.open(path, encoding="utf-8")
                except OSError:
                    continue
                with text:
                    for number, line in enumerate(text, 1):
                        if _in_line(code, line):
                            found.append("{}:{}".format(path, number))
    return found


def main():
    orphans = []
    for science in SCIENCES:
        if not uses_outside_table(science.code):
            orphans.append("{} — {}".format(science.title, science.effect))
    assert not orphans, "науки без эффекта в коде:\n  " + "\n  ".join(orphans)
    print("1. у каждой из {} наук есть эффект в коде: OK".format(len(SCIENCES)))

    # Множители, которые читают науки, на месте и дают ровно обещанное.
    from game.sciences import (antispy_multiplier, march_multiplier,
                               population_recovery_multiplier, prod_multiplier,
                               science_rate_multiplier, sell_gain_multiplier,
                               spy_resistance, storage_multiplier)
    assert prod_multiplier("grain", {"pashennoe"}) == 1.15
    assert prod_multiplier("silver", {"solevarenie"}) == 1.5
    assert science_rate_multiplier({"pismennost", "letopisanie", "knizhnica"}) == 2.1
    assert march_multiplier({"dorozhnoe"}) == 0.8
    assert abs(march_multiplier({"dorozhnoe", "putevoe"}) - 0.56) < 1e-9
    assert storage_multiplier({"zhitnitsa"}) == 1.2
    assert population_recovery_multiplier({"skotovodstvo"}) == 1.5
    assert antispy_multiplier({"taynaya_strazha"}) == 1.3
    assert spy_resistance({"sledopyt"}) == 0.75
    assert sell_gain_multiplier({"pribyl"}) == 1.2
    print("2. числа наук совпадают с описаниями: OK")

    # Тексты в списке исследований не обещают больше, чем даёт код.
    by_code = {s.code: s for s in SCIENCES}
    assert "вдвое" in by_code["yasnoglazie"].effect, by_code["yasnoglazie"].effect
    assert "втрое" not in by_code["yasnoglazie"].effect
    assert "доклады" in by_code["taynaya_strazha"].effect, by_code["taynaya_strazha"].effect
    assert "30%" in by_code["taynaya_strazha"].effect, by_code["taynaya_strazha"].effect
    print("3. «Ясновидение» обещает вдвое, «Тайная стража» — грубые доклады на 30%: OK")
    print("\nНАУКИ: ПРОВЕРКИ ПРОЙДЕНЫ")


if __name__ == "__main__":
    main()
