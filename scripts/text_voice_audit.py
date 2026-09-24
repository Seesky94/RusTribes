# -*- coding: utf-8 -*-
"""Вычитка текстов для игрока: где объясняют механику вместо того, чтобы сказать факт.

Правило проекта: в текстах для игрока — только то, что он видит и получает;
без лекций о том, как устроена механика, без «это даёт», «чем выше — тем»,
без обращений «помни», «учти», без определений в скобках.

Скрипт разбирает модули экранов и игровой логики, достаёт строковые литералы
(докстринги пропускает — они для разработчика) и помечает подозрительные
формулировки. Это не тест: он не падает, а пишет список в logs/text_voice_audit.txt,
чтобы вычитать глазами и поправить.

Запуск:  python scripts/text_voice_audit.py
"""
import ast
import io
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

OUT = ROOT / "logs" / "text_voice_audit.txt"

CYR = re.compile("[\u0400-\u04FF]")

# Правила вычитки: (метка, регулярка). Первое совпадение и решает метку.
RULES = [
    # Игроку не пересказывают, что делать с интерфейсом: кнопки стоят рядом,
    # а команды живут в «Инфо». В тексте остаётся факт, а не путь к нему.
    ("подсказка про кнопку", re.compile(
        r"(кнопк\w*|нажми\w*|\bжми\b|или командой|командой ниже|"
        r"открой «|загляни|кнопкой внизу)", re.I)),
    ("наставление игроку", re.compile(
        r"\b(помни|запомни|учти|учтите|заметь|обрати внимание|имей в виду|"
        r"не забудь|советуем|рекомендуем|лучше (?:всего|сразу)|"
        r"просто играй|ничего не делай)\b", re.I)),
    ("объяснение механики", re.compile(
        r"\b(это даёт|это позволит|это значит|это влияет|что даёт|что позволяет|"
        r"за счёт|благодаря|представляет собой|действует так|"
        r"учитывается|рассчитывается|считается по|по формуле)\b", re.I)),
    ("«чем … тем …»", re.compile(r"\bчем\s+\S+(?:\s+\S+)?\s*,?\s*тем\b", re.I)),
    ("причинная связка", re.compile(
        r"(,\s*потому что|,\s*так как|,\s*ведь\b|«?\s*поэтому\b|\bдля этого\b|"
        r"\bчтобы\b(?=\s+ты))", re.I)),
    ("определение после тире", re.compile(
        r"—\s*(это|это когда|он\b|она\b|они\b|ты\b|такой|те\b|то\b)", re.I)),
    ("термин механики", re.compile(
        r"\b(механик\w+|модификатор\w*|бонус\w*|штраф\w*|эффект\w*|"
        r"параметр\w*|значение показателя|процент\w*|формул\w*)\b", re.I)),
    ("пакетное пояснение «X: Y»", re.compile(r"\b(то есть|иначе говоря|а именно)\b", re.I)),
    ("оценочное «нельзя/надо» о механике", re.compile(
        r"\b(так (?:не )?должно|так быть не может|нельзя допустить|"
        r"не должен(?:а)? так|правильнее)\b", re.I)),
    ("напоминание про учёт", re.compile(
        r"\b(уже учтён\w*|уже учтен\w*|учтены|учитыва\w+|входят в|входит в|"
        r"не входит)\b", re.I)),
    ("что род НЕ делает", re.compile(
        r"\b(не участву\w+|не вступа\w+|не идут|не идёт|не дерутся|не дерётся|"
        r"не воюют|не ходят|не катят|не воскрес\w+|не возвраща\w+)\b", re.I)),
    ("условие в скобках", re.compile(r"\([^)]{18,}\)")),
    ("наставление-инструкция", re.compile(
        r"\b(тебе (?:нужно|стоит|надо|лучше)|можешь (?:взять|выбрать|зайти)|"
        r"перед тем как|не торопись|имей в виду|стоит (?:помнить|учесть|брать))\b", re.I)),
    ("объяснение пользы", re.compile(
        r"\b(прибавляет|снижает|усиливает|ослабляет|гасит|крепче|весомее|"
        r"полезн\w+|выгодн\w+|пригодит\w+)\b", re.I)),
    ("как устроено", re.compile(
        r"\b(работает так|устроен\w*|складывается|делится|умножается|влияет на|"
        r"зависит от того)\b", re.I)),
    ("совет в тексте", re.compile(
        r"\b(загляни|успей|попробуй|вкладывайся|не торопись|следи за|"
        r"подумай|вдумчиво|лучше (?:брать|строить|держать))\b", re.I)),
]

# Модули с текстами для игрока.
TARGETS = ["screens", "game"]


def _docstring_nodes(tree):
    out = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            body = getattr(node, "body", None) or []
            if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant) \
                    and isinstance(body[0].value.value, str):
                out.add(id(body[0].value))
    return out


def collect(path):
    """Строки для игрока из одного модуля: [(номер, метка, строка)]."""
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except SyntaxError:
        return []
    docs = _docstring_nodes(tree)
    found = []
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Constant) and isinstance(node.value, str)):
            continue
        if id(node) in docs:
            continue
        s = node.value
        if len(s) < 4 or not CYR.search(s):
            continue
        for label, rx in RULES:
            if rx.search(s):
                found.append((node.lineno, label, " ".join(s.split())))
                break
    return found


def main():
    rows = []
    for folder in TARGETS:
        for path in sorted((ROOT / folder).glob("*.py")):
            if path.name == "__init__.py":
                continue
            for lineno, label, text in collect(path):
                rows.append((str(path.relative_to(ROOT)), lineno, label, text))

    lines = ["Вычитка текстов для игрока (назидательность)", "=" * 70, ""]
    by_label = {}
    for rel, lineno, label, text in rows:
        by_label.setdefault(label, []).append(text)
    lines.append("Итого помечено: {} строк\n".format(len(rows)))
    for label in sorted(by_label, key=lambda k: -len(by_label[k])):
        lines.append("{} — {}".format(label, len(by_label[label])))
    lines.append("")
    for rel, lineno, label, text in rows:
        lines.append("{}:{}: [{}]\n    {}".format(rel, lineno, label, text))

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text("\n".join(lines), encoding="utf-8")

    print("Помечено {} строк в {} модулях.".format(
        len(rows), len({r[0] for r in rows})))
    for label in sorted(by_label, key=lambda k: -len(by_label[k])):
        print("  {:<38} {}".format(label, len(by_label[label])))
    print("Полный список: {}".format(OUT.relative_to(ROOT)))


if __name__ == "__main__":
    main()
