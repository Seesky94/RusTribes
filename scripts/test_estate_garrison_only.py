# -*- coding: utf-8 -*-
"""Владение защищает ТОЛЬКО гарнизон: армия владельца в городе не участвует
в обороне его владений. Без гарнизона владение падает даже от малой рати;
с гарнизоном бой идёт против гарнизона. Владелец получает уведомление."""
import asyncio
import os
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import aiosqlite

import db
import main as game_main


async def main():
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_estate_garrison_only.db")
    await db.init_db()
    va, vb = 999601, 999602
    for vk in (va, vb):
        async with aiosqlite.connect(db.DB_PATH) as d:
            for t in ("players", "buildings", "armies", "estates", "marches", "garrisons", "notifications"):
                col = "owner_vk_id" if t == "garrisons" else "vk_id"
                await d.execute(f"DELETE FROM {t} WHERE {col}=?", (vk,))
            await d.commit()
    await db.create_player(va, "Владелец", "polyane")
    await db.set_coords(va, 40, 40)
    await db.create_player(vb, "Захватчик", "polyane")
    await db.set_coords(vb, 45, 45)

    # Владение принадлежит va (x=50, y=50).
    estate_id = await db.create_wild_estate(50, 50, "pastbische", 2, int(time.time()) + 86400 * 30)
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("UPDATE estates SET vk_id=? WHERE id=?", (va, estate_id))
        await d.commit()

    # У владельца ОГРОМНАЯ армия в городе — но без гарнизона она не защищает.
    await db.add_army(va, "melee", 2000)
    await db.add_army(va, "cavalry", 2000)
    await db.add_army(vb, "melee", 50)

    # 1. Захват без гарнизона: слабая рать должна победить.
    march = {"vk_id": vb, "x": 50, "y": 50, "kind": "estate_capture", "army": {"melee": 50}}
    await game_main.handle_estate_capture_arrival(march)
    estate = await db.get_estate_at(50, 50)
    assert int(estate["vk_id"]) == vb, f"владение не захвачено при пустом гарнизоне: {estate['vk_id']}"
    army_vb = await db.get_army(vb)
    assert army_vb.get("melee", 0) > 0, f"вся рать захватчика пропала: {army_vb}"
    print("1. Без гарнизона владение пало, хоть у владельца 4000 воинов в городе: OK")

    # 2. Уведомление владельцу пришло.
    notes = await db.get_notifications(va)
    assert any("захвачено" in n["text"] for n in notes), notes
    print("2. Владелец получил уведомление о захвате: OK")

    # 3. Теперь владелец отбивает владение обратно и ставит гарнизон.
    await db.transfer_estate(estate_id, vb, va)
    await db.add_army(va, "melee", 1000)
    await db.add_garrison(va, 50, 50, {"melee": 300})
    estate = await db.get_estate_at(50, 50)
    assert int(estate["vk_id"]) == va
    # Захватчик пробует снова той же ратью — гарнизон 300 пехоты должен отбить.
    await db.add_army(vb, "melee", 50)
    march = {"vk_id": vb, "x": 50, "y": 50, "kind": "estate_capture", "army": {"melee": 50}}
    await game_main.handle_estate_capture_arrival(march)
    estate = await db.get_estate_at(50, 50)
    assert int(estate["vk_id"]) == va, f"гарнизон не отбил захват: {estate['vk_id']}"
    print("3. Гарнизон 300 пехоты отбил 50 пехоты захватчика: OK")

    # 4. Большая рать гарнизон осиливает — владение переходит.
    await db.add_army(vb, "melee", 1500)
    march = {"vk_id": vb, "x": 50, "y": 50, "kind": "estate_capture", "army": {"melee": 1500}}
    await game_main.handle_estate_capture_arrival(march)
    estate = await db.get_estate_at(50, 50)
    assert int(estate["vk_id"]) == vb, f"сильная рать не взяла гарнизон: {estate['vk_id']}"
    # Уцелевший гарнизон вернулся владельцу домой.
    army_va = await db.get_army(va)
    assert army_va.get("melee", 0) > 1000, f"гарнизон не вернулся владельцу: {army_va}"
    print("4. Сильная рать взяла владение, уцелевший гарнизон вернулся владельцу: OK")

    # 5. Весть о потере называет, какое именно владение и где, а рода войск
    #    зовутся по-русски: раньше приходило «Твоё владение отбито … melee ×300»,
    #    и владелец с десятком дач не знал ни какую потерял, ни где искать.
    from game.estates import TYPE_BY_CODE

    estate_title = TYPE_BY_CODE["pastbische"].title
    notes = await db.get_notifications(va)
    lost = [n["text"] for n in notes if "отбито" in n["text"]]
    assert lost, [n["text"] for n in notes]
    text = lost[-1]
    assert "«{}»".format(estate_title) in text, text
    assert "(50,50)" in text, text
    assert "пехота" in text, text
    for eng in ("melee", "ranged", "cavalry", "carrier", "flying"):
        assert eng not in text, text
    print("5. Весть о потере: имя владения, клетка и рода по-русски: OK")

    print("ТЕСТ «ГАРНИЗОН — ЕДИНСТВЕННЫЙ ЗАЩИТНИК ВЛАДЕНИЯ» ПРОЙДЕН")


asyncio.run(main())