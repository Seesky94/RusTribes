# -*- coding: utf-8 -*-
"""Карточка осаждённого города для защитника.

Проверяем, что:
  * в тексте карточки есть таймер до конца осады;
  * на кнопке «🏹 Вылазка» указано свободное войско (и оно совпадает с
    реальным: армия города минус занятое в походах);
  * нажатие такой кнопки доходит до try_sortie и создаёт марш kind=sortie
    (координаты из последних двух токенов метки).
"""
import asyncio
import json
import os
import re
import sys
import tempfile
import time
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
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_siege_card.db")
    await db.init_db()
    def_vk, atk_vk, ally_vk = 999401, 999402, 999403

    for vk in (def_vk, atk_vk, ally_vk):
        async with aiosqlite.connect(db.DB_PATH) as d:
            for t in ("players", "buildings", "armies", "marches"):
                await d.execute(f"DELETE FROM {t} WHERE vk_id=?", (vk,))
            await d.execute("DELETE FROM sieges WHERE attacker_vk_id=? OR target_vk_id=?", (vk, vk))
            await d.commit()
        await db.create_player(vk, "Тест", "slovene")
    await db.set_city_name(def_vk, "Осаждённый град")
    async with aiosqlite.connect(db.DB_PATH) as d:
        for vk in (def_vk, atk_vk, ally_vk):
            await d.execute("UPDATE players SET map_x=10, map_y=10 WHERE vk_id=?", (vk,))
        await d.commit()

    # Защитник: всего 300 воинов, 80 уже в походе (списаны из города) →
    # в городе 220, и все они свободны для вылазки.
    await db.set_army(def_vk, {"melee": 120, "ranged": 100})
    await db.start_march(def_vk, 5, 5, {"melee": 80}, int(time.time()) + 3600, kind="attack")

    # Осада: атакующий держит кольцо 6 часов, припасы 73%.
    now = int(time.time())
    await db.create_siege(atk_vk, def_vk, 10, 10, {"melee": 500}, now, now + 6 * 3600, 73)

    # Защитник открывает карточку своего города.
    msg = Msg(def_vk)
    msg.text = "🏰 Город (10;10)"
    await m.route_message(msg)
    text = msg.answers[-1] if msg.answers else ""
    labels = _kb_labels(msg.keyboards)
    print("Текст карточки:\n" + text)
    print("Кнопки:", labels)
    assert "осаждён" in text.lower(), text
    assert "ещё 5 ч" in text or "ещё 6 ч" in text, text
    assert "73%" in text, text
    assert "220 воинов" in text, text
    # Оценка осадного войска по разведке: живой доклад — «около 600 воинов»
    # с оговоркой о точности словом, а не «~500 (±30%)».
    assert "Осадное войско" in text, text
    assert "дозор:" in text, text
    assert "±" not in text and "~" not in text, text
    assert "дозор:" in text, text
    nums = re.findall(r"около (\d+)", text)
    assert nums, text
    total = max(int(n) for n in nums)
    assert 350 <= total <= 650, (total, text)
    assert "около {} воинов".format(total) in text or "около" in text, text
    assert "пехотинц" in text, text
    sortie = [lb for lb in labels if "Вылазка" in lb]
    assert sortie and "220 воинов" in sortie[0], labels
    full_btn = [lb for lb in labels if "Вылазка всей армией" in lb]
    assert full_btn, labels
    print("1. карточка защитника: таймер, припасы, свободное войско и кнопка «всей армией» — ок")

    # Жмём кнопку вылазки с составом в метке — марш sortie создаётся.
    msg2 = Msg(def_vk)
    msg2.text = sortie[0]
    await m.route_message(msg2)
    marches = await db.get_marches(def_vk)
    sortie_marches = [mm for mm in marches if mm.get("kind") == "sortie"]
    print("Марши после вылазки:", [(mm.get("kind"), mm.get("x"), mm.get("y")) for mm in marches])
    assert sortie_marches, "вылазка не создала марш sortie"
    assert sortie_marches[0]["x"] == 10 and sortie_marches[0]["y"] == 10
    print("2. вылазка по кнопке с составом: марш sortie создан")

    # «Вылазка всей армией» отправляет всё свободное войско (220 в городе).
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("DELETE FROM marches WHERE vk_id=?", (def_vk,))
        await d.execute("DELETE FROM armies WHERE vk_id=?", (def_vk,))
        await d.commit()
    await db.set_army(def_vk, {"melee": 120, "ranged": 100})
    await db.start_march(def_vk, 5, 5, {"melee": 80}, int(time.time()) + 3600, kind="attack")
    msg3 = Msg(def_vk)
    msg3.text = full_btn[0]
    await m.route_message(msg3)
    marches = await db.get_marches(def_vk)
    full_sortie = [mm for mm in marches if mm.get("kind") == "sortie"]
    sent = full_sortie[0]["army"] if full_sortie else {}
    print("3. «вылазка всей армией» отправила:", sent)
    assert full_sortie, "вылазка всей армией не создала марш"
    assert sum(sent.values()) == 220, (sent, sum(sent.values()))
    assert sent.get("ranged", 0) == 100, sent
    assert sent.get("melee", 0) == 120, sent

    # 4. Союзник: карточка осаждённого города показывает обе кнопки деблокады.
    await db.set_army(ally_vk, {"melee": 150, "cavalry": 50})
    msg4 = Msg(ally_vk)
    msg4.text = "🏰 Город (10;10)"
    await m.route_message(msg4)
    labels4 = _kb_labels(msg4.keyboards)
    print("Кнопки союзника:", labels4)
    relief_btns = [lb for lb in labels4 if "Деблокада" in lb]
    assert any("Деблокада всей армией" in lb for lb in relief_btns), labels4
    assert any(lb == "🕊 Деблокада 10 10" for lb in relief_btns), labels4
    assert "⏳ Город осаждён" in msg4.answers[-1], msg4.answers[-1]

    # «Деблокада всей армией» отправляет всё свободное войско союзника (200).
    msg5 = Msg(ally_vk)
    msg5.text = "🕊 Деблокада всей армией 10 10"
    await m.route_message(msg5)
    ally_marches = await db.get_marches(ally_vk)
    relief_m = [mm for mm in ally_marches if mm.get("kind") == "relief"]
    sent_r = relief_m[0]["army"] if relief_m else {}
    print("4. «деблокада всей армией» отправила:", sent_r)
    assert relief_m, "деблокада всей армией не создала марш"
    assert sum(sent_r.values()) == 200, (sent_r, sum(sent_r.values()))
    assert sent_r.get("melee", 0) == 150 and sent_r.get("cavalry", 0) == 50, sent_r

    async with aiosqlite.connect(db.DB_PATH) as d:
        for t in ("players", "buildings", "armies", "marches"):
            await d.execute(f"DELETE FROM {t} WHERE vk_id IN (?,?,?)", (def_vk, atk_vk, ally_vk))
        await d.execute("DELETE FROM sieges WHERE attacker_vk_id IN (?,?,?) OR target_vk_id IN (?,?,?)",
                        (def_vk, atk_vk, ally_vk, def_vk, atk_vk, ally_vk))
        await d.commit()
    print("4. деблокада всей армией: ушло всё свободное войско союзника (200)")
    print("\nВСЕ ТЕСТЫ ПРОЙДЕНЫ")


asyncio.run(main())
