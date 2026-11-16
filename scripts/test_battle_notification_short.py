# -*- coding: utf-8 -*-
"""Короткие уведомления о боях и разбор в летописи.

Проверяем:
  * notify_battle шлёт карточку боя — исход, причину, силы, строй, потери
    и добычу, — а разбор за кнопкой говорит то, чего в карточке нет: условия,
    как шёл бой по тактам и распорядок ратей;
  * в сообщение не попадают ни расстановка, ни картина боя — она за кнопкой;
  * полный текст сохраняется в battle_history.full_text;
  * разбор открыт: к вести о бое идёт кнопка «📜 Разбор боя N», а в «Вестях»
    разбор виден целиком (`config.SHOW_FULL_REPORT`);
  * «Назад» из записи возвращает к «Вестям».
"""
import asyncio
import json
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import aiosqlite
import db
import main as m
from game.battle import battle_card, format_for_attacker, resolve_pvp


class Msg:
    def __init__(self, vk_id, text=""):
        self.from_id = str(vk_id)
        self.text = text
        self.answers = []
        self.keyboards = []

    async def answer(self, text, **kwargs):
        self.answers.append(text)
        self.keyboards.append(kwargs.get("keyboard") or "")


def _kb_labels(keyboards):
    labels = []
    for kb in keyboards:
        if not kb:
            continue
        try:
            for row in json.loads(kb).get("buttons", []):
                labels.extend(btn.get("action", {}).get("label", "") for btn in row)
        except Exception:
            continue
    return labels


async def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_battle_short.db")
    await db.init_db()
    vk = 999701

    async with aiosqlite.connect(db.DB_PATH) as d:
        for t in ("players", "buildings", "armies", "trainings"):
            await d.execute(f"DELETE FROM {t} WHERE vk_id=?", (vk,))
        await d.commit()
    await db.create_player(vk, "Тест", "polyane")
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("UPDATE players SET map_x=10, map_y=10 WHERE vk_id=?", (vk,))
        await d.commit()

    # Бой с потерями и стеной: у разбора будет что сказать — условия, такты, строй.
    rep = resolve_pvp({"melee": 200, "cavalry": 100, "ranged": 120, "flying": 60},
                      {"carrier": 300, "healer": 20},
                      {"melee": 250, "cavalry": 80, "ranged": 100, "flying": 40}, 5)
    full = format_for_attacker(rep, "Аморальск", "Дмитрий")
    card = battle_card(rep, True, "Аморальск", "Дмитрий")
    # Разбор — дополнение к карточке: условия, как шёл бой, распорядок ратей.
    assert len(full.splitlines()) <= 26, full
    assert "🧭 Расстановка рати:" in full, full
    assert "⚙ Условия боя:" in full, full
    assert "⚔ Как шёл бой:" in full and "🛡 Свалка:" in full, full

    entry_id = await db.add_history(vk, "attack", "⚔", "Поход на «Аморальск» — победа",
                                    "добыча: золото +100", full=full)
    await m.notify_battle(vk, full, entry_id, card=card)

    # 1. В личку уходит карточка, а не разбор: get_notifications отдаёт свежие
    # сверху (ORDER BY id DESC).
    rows = await db.get_notifications(vk)
    short = rows[0]["text"]
    print(f"1. уведомление: {len(short.splitlines())} строк карточки, "
          f"разбор — {len(full.splitlines())}")
    assert short == card, short
    assert "⚔ Итог: рать уцелела" in short, short
    assert "⚔ Потери:" in short, short
    assert "🏰 Стена ур." in short, short
    for gone in ("🧭 Расстановка", "⚔ Как шёл бой", "🏹 Залпы", "⚑ События боя", "Крепит"):
        assert gone not in short, (gone, short)
    # Кнопка на разбор есть: разбор открыт.
    assert m.kb_battle_detail(entry_id) is not None
    assert any("Разбор боя" in lab for lab in _kb_labels([m.kb_battle_detail(entry_id)]))

    # 2. «Вести» показывают дело и разбор целиком — за кнопкой ходить не нужно.
    msg = Msg(vk)
    msg.text = "вести"
    await m.route_message(msg)
    out_news = msg.answers[-1]
    assert "Поход на «Аморальск»" in out_news, out_news
    assert "⚔ Как шёл бой:" in out_news, out_news
    assert "🧭 Расстановка рати:" in out_news, out_news
    print("2. «Вести» — дело и разбор целиком — ок")

    # 3. Кнопка «📜 Разбор боя N» из отправленной вести открывает разбор.
    msg2 = Msg(vk)
    msg2.text = "📜 Разбор боя {}".format(entry_id)
    await m.route_message(msg2)
    assert "Поход на «Аморальск»" in msg2.answers[-1], msg2.answers[-1]
    assert "⚔ Как шёл бой:" in msg2.answers[-1], "кнопка должна вернуть разбор"
    print("3. старая кнопка разбора открывает разбор — ок")

    # 4. «Назад» из записи → «Вести».
    msg3 = Msg(vk)
    msg3.text = "Назад"
    await m.route_message(msg3)
    assert "Поход на «Аморальск»" in msg3.answers[-1], msg3.answers[-1]
    print("4. «Назад» из записи -> «Вести» — ок")

    # 5. Победа с добычей: карточка несёт обоз, а разбор — распорядок ратей.
    rep_win = resolve_pvp({"melee": 900, "cavalry": 300, "ranged": 400, "flying": 150},
                          {"carrier": 600, "healer": 30},
                          {"melee": 60, "cavalry": 20, "ranged": 20, "flying": 10}, 5,
                          def_resources={"gold": 5000, "wood": 3000})
    assert rep_win["won"], "нужна победа с добычей"
    assert rep_win.get("loot"), "у победы должна быть добыча"
    full_win = format_for_attacker(rep_win, "Аморальск", "Дмитрий", loot_pending=True)
    card_win = battle_card(rep_win, True, "Аморальск", "Дмитрий", loot_pending=True)
    win_id = await db.add_history(vk, "attack", "⚔", "Поход на «Аморальск» — победа",
                                  "добыча", full=full_win)
    await m.notify_battle(vk, full_win, win_id, card=card_win)
    win_short = (await db.get_notifications(vk))[0]["text"]
    assert "📦 Обоз везёт добычу" in win_short, win_short
    assert "🧭 Расстановка" not in win_short, win_short
    assert "🧭 Расстановка рати:" in full_win, full_win
    print("5. карточка победы: обоз с добычей есть, распорядка нет — ок")

    async with aiosqlite.connect(db.DB_PATH) as d:
        for t in ("players", "buildings", "armies", "trainings"):
            await d.execute(f"DELETE FROM {t} WHERE vk_id=?", (vk,))
        await d.execute("DELETE FROM battle_history WHERE vk_id=?", (vk,))
        await d.execute("DELETE FROM notifications WHERE vk_id=?", (vk,))
        await d.commit()
    print("\nВСЕ ТЕСТЫ ПРОЙДЕНЫ")


asyncio.run(main())
