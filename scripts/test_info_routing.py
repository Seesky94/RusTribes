# -*- coding: utf-8 -*-
"""Справка «инфо» не расходится с роутером.

Берём «инфо» и выписываем из него все команды (текст в кавычках «…»), подставляем
вместо плейсхолдеров живые значения (X/Y → координаты, <род> → пехота, «…»)
и отправляем каждую команду живому `route_message`.

Тест падает, если:
  * документированная команда не маршрутизируется (роутер ответил
    «Не понял команду» или промолчал) — значит справка обещает то, чего нет;
  * в справке появился незнакомый плейсхолдер (нужно добавить его в SUBS);
  * ещё не заведено, но под рукой: «братчина переименовать <название>» — цена
    берётся из казны братчины, а проба идёт от игрока без братчины;
  * в «инфо» внезапно не осталось команд (сломался разбор).

Обратная сторона (команда есть в роутере, но её нет в справке) этим тестом не
ловится — он про то, что справка не врёт, а не про полноту перечня.
"""
import asyncio
import os
import re
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import aiosqlite

import db
import main as m
from screens.commands import INFO_TEXT

FALLBACK = "Не понял команду"

# Плейсхолдеры справки → живые значения. Новый плейсхолдер должен попасть сюда,
# иначе тест упадёт и заставит решить, чем его проверять.
SUBS = (
    (r"\bX\b", "5"),
    (r"\bY\b", "5"),
    (r"\[N\]", "1"),
    (r"<род>", "пехота"),
    (r"<число>", "5"),
    (r"<здание>", "избы"),
    (r"<наука>", "pashennoe"),
    (r"<номер>", "1"),
    (r"<имя>", "Хотен"),
    (r"<название>", "Новая"),
)


def documented_commands() -> list:
    """Все команды из «инфо»: кавычки «…», без иллюстративных огрызков с «…»."""
    out = []
    for raw in re.findall(r"«([^»]+)»", INFO_TEXT):
        if "…" in raw:  # «нанять …» — это ссылка в разделе про рода, не команда
            continue
        out.append(raw)
    return out


def concretize(cmd: str) -> str:
    probe = cmd
    for pat, val in SUBS:
        probe = re.sub(pat, val, probe)
    leftover = re.findall(r"<\w+>|\bX\b|\bY\b|\bN\b", probe)
    assert not leftover, "в справке неизвестный плейсхолдер {}: «{}»".format(leftover, cmd)
    return probe


class Msg:
    def __init__(self, vk_id, text):
        self.from_id = str(vk_id)
        self.text = text
        self.answers = []

    async def answer(self, text, **kwargs):
        self.answers.append(text)


async def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_info_routing.db")
    await db.init_db()
    vk = 999901
    await db.create_player(vk, "Тест", "polyane")
    # Ресурсы и серебро с запасом: команду проверяем на маршрутизацию, а не на
    # «не хватает средств» — иначе часть веток закроется раньше нужного места.
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute(
            "UPDATE players SET gold=999999, wood=999999, grain=999999, stone=999999, "
            "iron=999999, silver=9999, map_x=20, map_y=20 WHERE vk_id=?", (vk,))
        await d.commit()

    commands = documented_commands()
    assert len(commands) >= 40, "разбор «инфо» сломался: найдено {}".format(len(commands))

    probes, seen = [], set()
    for cmd in commands:
        probe = concretize(cmd)
        if probe in seen:
            continue
        seen.add(probe)
        probes.append((cmd, probe))

    failures = []
    for cmd, probe in probes:
        # Каждую команду проверяем с чистого главного экрана: предыдущая могла
        # оставить открытым подэкран и перехватить ввод.
        await db.set_menu(vk, "")
        msg = Msg(vk, probe)
        await m.route_message(msg)
        text = "\n".join(msg.answers)
        if FALLBACK in text or not text.strip():
            failures.append((cmd, probe, text or "(роутер промолчал)"))

    print("Команд в «инфо»: {}, проверено проб: {}".format(len(commands), len(probes)))
    if failures:
        print("\nКоманды, которые справка обещает, но роутер не понимает:")
        for cmd, probe, text in failures:
            print("  «{}» → проба «{}»:".format(cmd, probe))
            print("     ответ: {}".format(text.replace("\n", " | ")[:160]))
        return 1

    # Функциональная проверка хотя бы там, где легко ошибиться: «игрок <имя>»
    # должна открывать карточку чужого города, а не просто не падать.
    other = 999902
    await db.create_player(other, "Сосед", "polyane")
    await db.set_coords(other, 30, 30)
    await db.set_city_name(other, "Китеж")
    await db.set_menu(vk, "")
    card = Msg(vk, "игрок Китеж")
    await m.route_message(card)
    out = "\n".join(card.answers)
    assert "Китеж" in out and "(30,30)" in out, out
    print("«игрок Китеж» открывает карточку чужого города. OK")

    print("Все команды из «инфо» маршрутизируются. OK")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
