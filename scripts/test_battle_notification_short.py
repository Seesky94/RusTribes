# -*- coding: utf-8 -*-
"""Короткие уведомления о боях и полный отчёт в летописи.

Проверяем:
  * notify_battle шлёт дайджест — исход, силы, потери, уцелевшие и добычу,
    а расстановка и картина сечи остаются в полном отчёте (кнопка);
  * в дайджест не попадают расстановка ратей и летопись ходов;
  * для боя с добычей в дайджест попадает строка обоза;
  * полный текст сохраняется в battle_history.full_text;
  * «Вести» показывают полный отчёт последнего боя;
  * нажатие кнопки «📜 Полный отчёт N» открывает сохранённую запись целиком;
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
from game.battle import resolve_pvp, format_for_attacker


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

    # Отчёт о проигранном бое — длинный, с потерями, без добычи.
    rep = resolve_pvp({"melee": 200, "cavalry": 100, "ranged": 120, "flying": 60},
                      {"carrier": 300, "healer": 20},
                      {"melee": 250, "cavalry": 80, "ranged": 100, "flying": 40}, 5)
    full = format_for_attacker(rep, "Аморальск", "Дмитрий")
    assert len(full.splitlines()) > 20, "нужен длинный отчёт"

    entry_id = await db.add_history(vk, "attack", "⚔", "Поход на «Аморальск» — победа",
                                    "добыча: золото +100", full=full)
    await m.notify_battle(vk, full, entry_id)

    # 1. Уведомление — дайджест: исход, уцелевшие и потери, но не расстановка.
    # get_notifications отдаёт свежие сверху (ORDER BY id DESC).
    rows = await db.get_notifications(vk)
    short = rows[0]["text"]
    print(f"1. уведомление: {len(short.splitlines())} строк из {len(full.splitlines())}")
    assert short.splitlines()[0] == full.splitlines()[0], "исход первым"
    assert "⚔ Итог: рать уцелела" in short, short
    assert "⚔ Потери:" in short, short
    assert "🧭 Расстановка" not in short, short
    assert "Сеча по фазам" not in short, short
    assert "События боя" not in short, short
    assert short.endswith("…"), short
    # Дайджест — не больше половины отчёта и не длиннее 12 строк. Стена в нём
    # нужна: по ней и понятно, почему приступ не удался.
    assert "🏰 Стена ур." in short, short
    assert len(short.splitlines()) <= 12, short
    assert len(short.splitlines()) < len(full.splitlines()) // 2, "дайджест должен быть коротким"
    kb = json.loads(m.kb_full_report(entry_id))
    labels = [btn.get("action", {}).get("label", "")
              for row in kb.get("buttons", []) for btn in row]
    assert "📜 Полный отчёт {}".format(entry_id) in labels, labels

    # 2. «Вести» показывают полный отчёт последнего боя.
    msg = Msg(vk)
    msg.text = "вести"
    await m.route_message(msg)
    assert "Полный отчёт последнего боя" in msg.answers[-1], msg.answers[-1]
    assert full in msg.answers[-1], "в «Вестях» должен быть полный текст отчёта"
    print("2. «Вести» показывают полный отчёт — ок")

    # 3. Кнопка «📜 Полный отчёт N» открывает запись целиком.
    msg2 = Msg(vk)
    msg2.text = "📜 Полный отчёт {}".format(entry_id)
    await m.route_message(msg2)
    assert "Поход на «Аморальск»" in msg2.answers[-1], msg2.answers[-1]
    assert full in msg2.answers[-1], "кнопка должна открыть сохранённую летопись"
    print("3. кнопка «Полный отчёт N» открывает запись — ок")

    # 4. «Назад» из записи → «Вести».
    msg3 = Msg(vk)
    msg3.text = "Назад"
    await m.route_message(msg3)
    assert "Полный отчёт последнего боя" in msg3.answers[-1], msg3.answers[-1]
    print("4. «Назад» из записи -> «Вести» — ок")

    # 5. В бою с добычей дайджест несёт строку обоза, а расстановка уходит в отчёт.
    rep_win = resolve_pvp({"melee": 900, "cavalry": 300, "ranged": 400, "flying": 150},
                          {"carrier": 600, "healer": 30},
                          {"melee": 60, "cavalry": 20, "ranged": 20, "flying": 10}, 5,
                          def_resources={"gold": 5000, "wood": 3000})
    assert rep_win["won"], "нужна победа с добычей"
    assert rep_win.get("loot"), "у победы должна быть добыча"
    full_win = format_for_attacker(rep_win, "Аморальск", "Дмитрий", loot_pending=True)
    win_id = await db.add_history(vk, "attack", "⚔", "Поход на «Аморальск» — победа",
                                  "добыча", full=full_win)
    await m.notify_battle(vk, full_win, win_id)
    win_short = (await db.get_notifications(vk))[0]["text"]
    assert "📦 Обоз везёт добычу" in win_short, win_short
    assert "🧭 Расстановка" not in win_short, win_short
    assert full_win.splitlines()[0] in win_short, win_short
    print("5. дайджест победы: обоз с добычей есть, расстановки нет — ок")

    async with aiosqlite.connect(db.DB_PATH) as d:
        for t in ("players", "buildings", "armies", "trainings"):
            await d.execute(f"DELETE FROM {t} WHERE vk_id=?", (vk,))
        await d.execute("DELETE FROM battle_history WHERE vk_id=?", (vk,))
        await d.execute("DELETE FROM notifications WHERE vk_id=?", (vk,))
        await d.commit()
    print("\nВСЕ ТЕСТЫ ПРОЙДЕНЫ")


asyncio.run(main())
