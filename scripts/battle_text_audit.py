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

from game.battle import format_for_attacker, format_for_defender, resolve_pvp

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


def _battle(atk, sup, deff, kw, seed):
    random.seed(seed)
    return resolve_pvp(atk, sup, deff, kw.get("chastokol_level", 0),
                       def_resources=dict(RES),
                       scale_winner_losses=True,
                       **{k: v for k, v in kw.items() if k != "chastokol_level"})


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
            for side, text in (("АТАКУЮЩИЙ", format_for_attacker(report, "Коноха", "Илья",
                                                                loot_pending=bool(report.get("loot")))),
                               ("ЗАЩИТНИК", format_for_defender(report, "Коноха"))):
                head = "=== [{}] {} · прогон {} · {} ===".format(
                    name, side, rep + 1, "победа атакующего" if report["won"] else "отбились")
                buf += [head, text, ""]
                for p in _lint(text):
                    problems.append("[{} · {}] {}".format(name, side, p))
    OUT.parent.mkdir(exist_ok=True)
    io.open(OUT, "w", encoding="utf-8").write("\n".join(buf))
    print("отчётов: {} · строк: {} · файл: {}".format(total * 2, len(buf), OUT))
    print("подозрительных мест: {}".format(len(problems)))
    for p in problems:
        print("  " + p)


if __name__ == "__main__":
    main()
