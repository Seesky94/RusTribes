"""Регрессия: «Назад» из «Вестей» не зацикливается на самих вестях.

send_notifications_menu раньше не выставлял собственное меню — после просмотра
полного отчёта (menu оставалось history:N) второй «Назад» снова открывал
«Вести» (цикл). Теперь «Вести» ставят меню=notifications, а «Назад» из них
ведёт обратно в «📋 Меню».
"""
import asyncio
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import aiosqlite

import db
import main as m


class Msg:
    def __init__(self, vk_id, text=""):
        self.from_id = str(vk_id)
        self.text = text
        self.answers = []

    async def answer(self, text, **kwargs):
        self.answers.append(text)


async def _menu(vk):
    return dict(await db.get_player(vk))["menu"]


async def _clear(vk):
    async with aiosqlite.connect(db.DB_PATH) as d:
        for t in ("players", "buildings", "armies", "battle_history"):
            await d.execute(f"DELETE FROM {t} WHERE vk_id=?", (vk,))
        await d.execute("DELETE FROM notifications WHERE vk_id=?", (vk,))
        await d.commit()


async def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_notif_back.db")
    await db.init_db()
    vk = 9_999_031
    await _clear(vk)
    await db.create_player(vk, "Тест", "polyane")
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("UPDATE players SET map_x=10, map_y=10 WHERE vk_id=?", (vk,))
        await d.commit()

    # Меню → «Вести» → «Назад» → снова Меню (не Вести).
    m1 = Msg(vk, "меню")
    await m.route_message(m1)
    assert "📋 Меню" in m1.answers[-1] and await _menu(vk) == "menu"

    m2 = Msg(vk, "Вести")
    await m.route_message(m2)
    assert "Вести" in m2.answers[-1]
    assert await _menu(vk) == "notifications", "«Вести» должны ставить меню=notifications"

    m3 = Msg(vk, "Назад")
    await m.route_message(m3)
    out = m3.answers[-1]
    assert "📋 Меню" in out and "Вести —" not in out, "«Назад» из Вестей ушёл в сами вести: " + out
    assert await _menu(vk) == "menu"
    print("1. Меню → Вести → Назад → Меню: OK")

    # Цикл из пользовательского бага: полный отчёт → Вести → Назад → Меню (не Вести).
    entry = await db.add_history(vk, "attack", "⚔", "Поход на «Град» — победа", "добыча: золото +100", full="Полный отчёт текстом")
    m4 = Msg(vk, "📜 Полный отчёт {}".format(entry))
    await m.route_message(m4)
    assert m4.answers[-1].startswith("📜")
    # Первый «Назад» из записи → «Вести».
    m5 = Msg(vk, "Назад")
    await m.route_message(m5)
    assert "Вести —" in m5.answers[-1]
    assert await _menu(vk) == "notifications", "после Возврата из отчёта меню = notifications"
    # Второй «Назад» — раньше снова открывал Вести (цикл); теперь → Меню.
    m6 = Msg(vk, "Назад")
    await m.route_message(m6)
    out6 = m6.answers[-1]
    assert "📋 Меню" in out6 and "Вести —" not in out6, "второй «Назад» зациклился на Вестях: " + out6
    assert await _menu(vk) == "menu"
    print("2. Полный отчёт → Вести → Назад → Меню (цикл закрыт): OK")

    async with aiosqlite.connect(db.DB_PATH) as d:
        for t in ("players", "buildings", "armies", "battle_history"):
            await d.execute(f"DELETE FROM {t} WHERE vk_id=?", (vk,))
        await d.execute("DELETE FROM notifications WHERE vk_id=?", (vk,))
        await d.commit()
    print("ВСЕ ТЕСТЫ «ВЕСТИ НАЗАД» ПРОЙДЕНЫ")


asyncio.run(main())