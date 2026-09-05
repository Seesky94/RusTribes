# -*- coding: utf-8 -*-
"""Регрессионные тесты багов захвата владений и кнопки «Знамёна».

1. Кнопка «🏳 Знамёна» из меню реально открывает экран знамён
   (раньше роутер отвечал «Не понял команду» — не хватало записи
   в TOP_LEVEL_COMMANDS).
2. После успешного захвата выжившая рать остаётся гарнизоном владения,
   а итог захвата попадает в «Вести» (лог не теряется).
3. Если запрошенный род в походе, но есть другие свободные боевые
   воины — поход уходит ими (раньше: «нет свободных боевых воинов»
   при полном городе).
"""
import asyncio
import os
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import aiosqlite

import db
import main as m
from screens.commands import TOP_LEVEL_COMMANDS, norm


class Msg:
    def __init__(self, vk_id, text=""):
        self.from_id = str(vk_id)
        self.text = text
        self.answers = []

    async def answer(self, text, **kwargs):
        self.answers.append(text)


def test_banner_button_in_top_level_commands():
    """«Знамёна» и кнопка с эмодзи доступны диспетчеру навигации."""
    assert "знамёна" in TOP_LEVEL_COMMANDS, TOP_LEVEL_COMMANDS
    assert "🏳 знамёна" in TOP_LEVEL_COMMANDS, TOP_LEVEL_COMMANDS
    assert norm("🏳 Знамёна") == "🏳 знамёна"
    assert norm("знамёна") == "знамёна"


async def _banner_opens_screen():
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_banner_btn.db")
    await db.init_db()
    vk = 998811
    await db.create_player(vk, "Знаменосец", "polyane")
    await db.set_coords(vk, 50, 50)
    await db.set_menu(vk, "menu")

    msg = Msg(vk, "🏳 Знамёна")
    await m.route_message(msg)
    out = " ".join(msg.answers)
    assert "Знамёна рати" in out, out
    assert "получено:" in out, out
    assert "Не понял команду" not in out, out


def test_banner_button_opens_screen():
    asyncio.run(_banner_opens_screen())


async def _mk_player(vk, name="Князь", x=40, y=40):
    await db.create_player(vk, name, "polyane")
    await db.set_coords(vk, x, y)


async def _capture_garrisons_and_logs():
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_cap_garrison.db")
    await db.init_db()
    vk = 998812
    await _mk_player(vk)
    await db.add_army(vk, "melee", 60)
    await db.add_army(vk, "carrier", 5)

    eid = await db.create_wild_estate(70, 70, "pastbische", 1,
                                      int(time.time()) + 86400 * 30)
    assert eid, "владение не создано"

    msg = Msg(vk)
    player = dict(await db.get_player(vk))
    await m.handle_estate_capture(msg, player, 70, 70, selected={"melee": 50})
    marches = [x for x in await db.get_marches(vk) if x["kind"] == "estate_capture"]
    assert marches, "поход на захват не создан"
    assert "выступил на захват" in " ".join(msg.answers)

    await m.handle_estate_capture_arrival(marches[0])

    estate = await db.get_estate_at(70, 70)
    assert estate and int(estate["vk_id"]) == vk, "владение не захвачено"

    garrisons = await db.get_garrisons_at(70, 70)
    total_g = sum(sum(g.get("army", {}).values()) for g in garrisons)
    assert garrisons and total_g > 0, "гарнизон после захвата пуст"

    hist = await db.get_history(vk)
    assert any(h["title"].startswith("Владение") for h in hist), hist

    notes = await db.get_notifications(vk)
    joined = "\n".join(n["text"] for n in notes)
    assert "теперь работает на тебя" in joined or "гарнизоне" in joined, joined


def test_capture_garrisons_and_logs():
    asyncio.run(_capture_garrisons_and_logs())


async def _capture_fills_from_free_combat():
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_cap_fill.db")
    await db.init_db()
    vk = 998813
    await _mk_player(vk)
    # Убираем стартовое войско, ставим ровно: пехота вся «в походе»,
    # свободны конница и обозники.
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("DELETE FROM armies WHERE vk_id=?", (vk,))
        await d.commit()
    await db.add_army(vk, "melee", 10)
    await db.add_army(vk, "cavalry", 10)
    await db.add_army(vk, "carrier", 5)
    await db.start_march(vk, 10, 10, {"melee": 10}, int(time.time()) + 99999,
                         kind="return")

    eid = await db.create_wild_estate(70, 70, "pastbische", 1,
                                      int(time.time()) + 86400 * 30)
    assert eid, "владение не создано"

    msg = Msg(vk)
    player = dict(await db.get_player(vk))
    # Просим пехоту, но она в походе — поход должен уйти конницей.
    await m.handle_estate_capture(msg, player, 70, 70, selected={"melee": 5})
    out = " ".join(msg.answers)
    assert "нет свободных боевых воинов" not in out, out
    assert "Всё войско уже в походе" not in out, out
    marches = [x for x in await db.get_marches(vk) if x["kind"] == "estate_capture"]
    assert marches, "поход на захват не создан при занятой пехоте"
    sent = marches[0]["army"]
    assert sent.get("cavalry", 0) >= 5, sent
    assert "свободным войском" in out, out


def test_capture_fills_from_free_combat():
    asyncio.run(_capture_fills_from_free_combat())


if __name__ == "__main__":
    test_banner_button_in_top_level_commands()
    asyncio.run(_banner_opens_screen())
    asyncio.run(_capture_garrisons_and_logs())
    asyncio.run(_capture_fills_from_free_combat())
    print("\nВСЕ ТЕСТЫ ЗАХВАТА И ЗНАМЁН ПРОЙДЕНЫ")