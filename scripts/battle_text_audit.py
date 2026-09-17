# -*- coding: utf-8 -*-
"""Вычитка отчётов о бое на живых прогонах.

Гоняет десятки боёв разного состава и обоими сторонами (атакующий и защитник),
пишет полные тексты в logs/battle_text_audit.txt и отдельно помечает подозрительные
сочетания: дубли соседних строк, осиротевшие «×0», неверное согласование
числительных, слишком длинные уведомления и прочее, что не поймаешь тестом на
конкретную фразу.

Запуск:  python scripts/battle_text_audit.py
"""
import io
import os
import random
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import config

from game.battle import battle_card, format_for_attacker, format_for_defender, resolve_pvp

OUT = Path(__file__).resolve().parent.parent / "logs" / "battle_text_audit.txt"

MELEE = {"melee": 400, "cavalry": 150, "ranged": 200, "flying": 60, "mercenary": 40}
FIELD = {"melee": 380, "cavalry": 140, "ranged": 180, "flying": 50, "mercenary": 30}
SUPPORT = {"healer": 40, "caster": 12, "carrier": 300}
SMALL = {"melee": 8, "cavalry": 2}
TINY = {"melee": 1}
HUGE = {"melee": 9000, "cavalry": 4000, "ranged": 6000, "flying": 2000, "mercenary": 1500}
GLASS = {"mercenary": 300}
MIRROR = {"melee": 300, "cavalry": 120, "ranged": 150, "flying": 40}

RES = {"gold": 40000, "wood": 50000, "grain": 30000, "stone": 20000, "iron": 15000}

SCENARIOS = [
    # имя, атакующие боевые, атакующая поддержка, защитники, kwargs
    ("поле равных ратей", MELEE, SUPPORT, dict(FIELD, **SUPPORT), {"field": True}),
    ("поле, перевес врага", SMALL, {}, dict(MELEE, **SUPPORT), {"field": True}),
    ("поле, лёгкая победа", HUGE, SUPPORT, dict(MELEE, **SUPPORT), {"field": True}),
    ("осада, взятие города", MELEE, SUPPORT, dict(FIELD, **SUPPORT), {"march_kind": "siege"}),
    ("осада, отбит приступ", SMALL, {}, dict(HUGE, **SUPPORT), {"march_kind": "siege"}),
    ("налёт врасплох", MELEE, SUPPORT, dict(FIELD, **SUPPORT), {"march_kind": "rob"}),
    ("поход за полоном", HUGE, SUPPORT, dict(SMALL, **SUPPORT), {"march_kind": "slaves"}),
    ("зеркальные рати", MIRROR, SUPPORT, dict(MIRROR, **SUPPORT), {"field": True}),
    ("наёмники против строя", GLASS, {}, dict(MELEE, **SUPPORT), {"field": True}),
    ("горстка на горстку", SMALL, {"healer": 1}, dict(SMALL), {"field": True}),
    ("один воин в поле", TINY, {}, TINY, {"field": True}),
    ("без защитников", MELEE, SUPPORT, {}, {"march_kind": "attack"}),
    ("город на валах", MELEE, SUPPORT, dict(FIELD, **SUPPORT),
     {"chastokol_level": 5, "siege_train": True}),
    ("без обоза и лекарей", MELEE, {}, dict(FIELD, **SUPPORT), {"field": True}),
    ("ратный сбор", MELEE, SUPPORT, dict(FIELD, **SUPPORT), {"march_kind": "rally"}),
    ("тысячи в поле", HUGE, SUPPORT, dict(HUGE, **SUPPORT), {"field": True}),
    ("лагерь ватаги", MELEE, SUPPORT, dict(SMALL, **SUPPORT),
     {"field": True, "march_kind": "camp"}),
    ("лагерь ватаги, отбились", SMALL, {}, dict(MELEE, **SUPPORT),
     {"field": True, "march_kind": "camp"}),
]

LINT_PATTERNS = [
    ("пустое значение", re.compile(r"\bNone\b|%[sd]\b|\{[a-z_]+\}")),
    ("осиротевший ноль", re.compile(r"×0\b|\b0 воин|\(0 из 0")),
    ("двойной пробел внутри", re.compile(r"[^\s]  +[^\s]")),
    ("битый разделитель", re.compile(r"·\s*·|:\s*,|,\s*,|\.\s*\.")),
    ("плюс-минус ноль", re.compile(r"[+−]\s*0\b(?!%)")),
    ("подозрительный перевес", re.compile(r"перевес (врага )?×1(?![.\d])")),
    ("двойной знак", re.compile(r"\.\.|,,|;;")),
    ("осиротевшая стрелка", re.compile(r"→\s*(?:\n|$)")),
]

# Предел длины карточки боя. Перечни в ней стоят столбиком (по роду на строку),
# поэтому три десятка строк — это порядок: в самой крупной сечи с обозом, тылом
# и потерями врага больше и не набирается.
_CARD_MAX_LINES = 32


def _loot_pending(report: dict, kw: dict) -> bool:
    """Добыча едет с обозом — или сдаётся сразу.

    Обоз везёт трофеи у походов и сборов (и до склада они доедут по возвращении
    рати). А у лагеря ватаги и у взятого города добыча попадает в казну тут же:
    обозу везти некуда — рать остаётся в поле.
    """
    if not report.get("loot"):
        return False
    if kw.get("march_kind") == "camp":
        return False
    return not (kw.get("march_kind") == "siege" and report.get("won"))


def _battle(atk, sup, deff, kw, seed):
    random.seed(seed)
    kw = dict(kw)
    # Полевой бой зовётся в игре своим именем («встречный бой», «вылазка»): без
    # него отчёт читает полевую сечь городским голосом и врёт про ворота.
    if kw.get("field"):
        kw.setdefault("march_kind", "meet")
        # И место боя: в игре его берут из клетки похода, а карточка без него
        # теряет координаты в первой же строке.
        kw.setdefault("place", (12, 30))
    report = resolve_pvp(atk, sup, deff, kw.get("chastokol_level", 0),
                         # Добычу грабят у города: в поле её берут не казной, а
                         # обозом разбитой рати (встречный бой считает её отдельно).
                         def_resources=None if kw.get("field") else dict(RES),
                         scale_winner_losses=True,
                         **{k: v for k, v in kw.items() if k != "chastokol_level"})
    # Полон считает сам поход (game/resolve.py), а не движок сечи: в отчёте
    # без этого числа строка о полоне ни разу не читается — и её двойной
    # пробел («уведено:  96») было некому поймать.
    if kw.get("march_kind") == "slaves" and report.get("won"):
        report["slaves"] = 96
        report["slave_gold"] = 96 * config.SLAVE_GOLD_PER
    return report


def _lint(text: str) -> list[str]:
    out = []
    lines = text.splitlines()
    for i, ln in enumerate(lines):
        for name, pat in LINT_PATTERNS:
            if pat.search(ln):
                out.append("{}: {}".format(name, ln.strip()[:110]))
        if ln.strip() and i and ln.strip() == lines[i - 1].strip():
            out.append("дубль соседней строки: " + ln.strip()[:110])
        if len(ln) > 110:
            out.append("длинная строка ({}): {}".format(len(ln), ln.strip()[:110]))
    if len(text) > 4096:
        out.append("длина {} символов — больше лимита сообщения ВК".format(len(text)))
    return out


def main() -> None:
    random.seed(1)
    buf: list[str] = []
    problems: list[str] = []
    total = 0
    for name, atk, sup, deff, kw in SCENARIOS:
        for rep in range(3):
            total += 1
            seed = 1000 + rep * 17 + len(name)
            report = _battle(atk, sup, deff, kw, seed)
            for kind, side, text in (                    ("ОТЧЁТ", "АТАКУЮЩИЙ", format_for_attacker(
                        report, "Коноха", "Илья", loot_pending=_loot_pending(report, kw))),
                    ("ОТЧЁТ", "ЗАЩИТНИК", format_for_defender(report, "Коноха")),
                    # Карточка — то, что игрок читает первым: её вычитываем
                    # теми же глазами, а заодно следим, чтобы она не разрослась.
                    ("КАРТОЧКА", "АТАКУЮЩИЙ", battle_card(
                        report, True, "Коноха", "Илья", loot_pending=_loot_pending(report, kw))),
                    ("КАРТОЧКА", "ЗАЩИТНИК", battle_card(
                        report, False, "Коноха", loot_pending=_loot_pending(report, kw)))):
                head = "=== [{}] {} {} · прогон {} · {} ===".format(
                    name, kind, side, rep + 1,
                    "победа атакующего" if report["won"] else "отбились")
                buf += [head, text, ""]
                for p in _lint(text):
                    problems.append("[{} · {} · {}] {}".format(name, kind, side, p))
                # Карточка — экран, а не летопись, но перечни в ней теперь стоят
                # столбиком (по роду на строку): у самой крупной сечи с обозом,
                # тылом и потерями врага их набирается на три десятка. Стрежём
                # ширину строки — она-то и превращала карточку в кашу на
                # телефоне, — а не число строк.
                if kind == "КАРТОЧКА" and len(text.splitlines()) > _CARD_MAX_LINES:
                    problems.append("[{} · КАРТОЧКА · {}] карточка длиннее {} строк ({})".format(
                        name, side, _CARD_MAX_LINES, len(text.splitlines())))
    OUT.parent.mkdir(exist_ok=True)
    io.open(OUT, "w", encoding="utf-8").write("\n".join(buf))
    print("боёв: {} · текстов: {} · строк: {} · файл: {}".format(
        total, total * 4, len(buf), OUT))
    print("подозрительных мест: {}".format(len(problems)))
    for p in problems:
        print("  " + p)


if __name__ == "__main__":
    main()
