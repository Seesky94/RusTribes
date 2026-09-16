# -*- coding: utf-8 -*-
"""Потери тыла при разгроме: жрецы/целители/обоз больше не бессмертны.

Проверяет:
  * проигравшая сторона теряет часть поддержки (основной случай);
  * победитель, устоявший в строю, поддержки не теряет вовсе;
  * погоня конницей увеличивает потери тыла бегущих;
  * поддержка не попадает в потери без разгрома.
"""
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from game.battle import resolve_pvp, support_losses

SUPPORT = ("caster", "healer", "carrier")


def _sup(d: dict) -> dict:
    return {k: v for k, v in d.items() if k in SUPPORT}


def main() -> None:
    fails = 0

    # 1. Проигравший теряет часть тыла.
    random.seed(7)
    res = resolve_pvp({"melee": 100, "ranged": 50}, {"caster": 50, "healer": 20, "carrier": 30},
                      {"melee": 500, "cavalry": 200, "ranged": 200},
                      chastokol_level=0, march_kind="attack", field=True)
    if not res["won"]:
        lost = sum(_sup(res["losses_a"]).values())
        if lost <= 0:
            print("ПРОВАЛ: проигравший не потерял поддержку")
            fails += 1
        elif lost > 100:
            print("ПРОВАЛ: потери поддержки слишком велики:", lost, "из 100")
            fails += 1
        else:
            print("ok: проигравший потерял {} из 100 поддержки".format(lost))
    else:
        print("ПРОВАЛ: слабый атакующий неожиданно победил")
        fails += 1

    # 2. Победитель в строю поддержки не теряет.
    random.seed(7)
    res = resolve_pvp({"melee": 500, "cavalry": 200, "ranged": 200}, {"caster": 50, "healer": 20},
                      {"melee": 150, "ranged": 80, "caster": 50, "healer": 20, "carrier": 30},
                      chastokol_level=0, march_kind="attack", field=True)
    if res["won"]:
        sup = _sup(res["losses_a"])
        if sup:
            print("ПРОВАЛ: победитель потерял поддержку:", sup)
            fails += 1
        else:
            print("ok: победитель в строю не теряет поддержку")
    else:
        print("ПРОВАЛ: сильный атакующий проиграл равному — тест недействителен")
        fails += 1

    # 3. Погоня увеличивает потери тыла бегущих.
    # Жребий ставим один и тот же: проверяем долю погони, а не удачу броска —
    # у вдовы потерь есть 15% шанс не потерять никого, и тогда погоня
    # «не увеличивала» потери просто потому, что её бросок выпал пустым.
    random.seed(11)
    small = support_losses({"caster": 100}, loser=True, fled=True, pursued=False)
    random.seed(11)
    big = support_losses({"caster": 100}, loser=True, fled=True, pursued=True)
    if sum(big.values()) > sum(small.values()):
        print("ok: погоня увеличивает потери тыла ({} против {})".format(
            sum(big.values()), sum(small.values())))
    else:
        print("ПРОВАЛ: погоня не увеличила потери тыла")
        fails += 1

    # 4. Без разгрома поддержки нет потерь.
    none = support_losses({"caster": 100}, loser=False, fled=False, pursued=False)
    if not none:
        print("ok: устоявшая рать тыл не теряет")
    else:
        print("ПРОВАЛ: устоявшаяся рать потеряла поддержку:", none)
        fails += 1

    # 5. Статистика: у проигравших тыл теряется чаще, чем у победителей.
    loser_total = winner_total = 0
    for s in range(20):
        random.seed(200 + s)
        r = resolve_pvp({"melee": 420, "cavalry": 140, "ranged": 140}, {"caster": 30},
                        {"melee": 300, "cavalry": 100, "ranged": 100, "caster": 30},
                        chastokol_level=0, march_kind="attack", field=True)
        atk_sup = sum(_sup(r["losses_a"]).values())
        dfn_sup = sum(_sup(r["losses_d"]).values())
        if r["won"]:
            winner_total += atk_sup
            loser_total += dfn_sup
        else:
            winner_total += dfn_sup
            loser_total += atk_sup
    if loser_total > winner_total:
        print("ok: за 20 боёв проигравшие потеряли {} тыла, победители — {}".format(
            loser_total, winner_total))
    else:
        print("ПРОВАЛ: перекос не в сторону проигравших ({} против {})".format(
            loser_total, winner_total))
        fails += 1

    print("Итог: {} провалов".format(fails))
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
