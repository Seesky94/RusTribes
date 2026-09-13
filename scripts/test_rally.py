"""Ратный сбор братчины: создание, вступление войском, отмена, бой на точке."""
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


class Msg:
    def __init__(self, vk_id, text):
        self.from_id = str(vk_id)
        self.text = text
        self.answers = []

    async def answer(self, text, **kwargs):
        self.answers.append(text)


async def send(vk, text):
    m = Msg(vk, text)
    await game_main.route_message(m)
    return " ".join(m.answers)


async def reset(vks):
    async with aiosqlite.connect(db.DB_PATH) as d:
        for t in ("players", "buildings", "armies", "sciences", "clan_members",
                  "notifications", "marches"):
            for vk in vks:
                await d.execute(f"DELETE FROM {t} WHERE vk_id=?", (vk,))
        await d.execute("DELETE FROM rallies")
        await d.execute("DELETE FROM clans")
        await d.execute("DELETE FROM clan_diplomacy")
        await d.commit()


async def main():
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_rally.db")
    await db.init_db()
    va, vb, vc, vd = 999111, 999112, 999113, 999114
    await reset([va, vb, vc, vd])
    for vk, name in ((va, "Глава"), (vb, "Старшина"), (vc, "Дружинник"), (vd, "Враг")):
        await db.create_player(vk, name, "polyane")
        await db.set_coords(vk, 20 + vk % 10, 40)
    await db.set_coords(vd, 50, 60)  # вражеский город
    async with aiosqlite.connect(db.DB_PATH) as d:
        for vk in (va, vb, vc):
            await d.execute("DELETE FROM armies WHERE vk_id=?", (vk,))
        await d.commit()
    await db.add_army(va, "melee", 80)
    await db.add_army(vc, "melee", 50)
    await db.add_army(vd, "melee", 1)
    await send(va, "братчина создать Дружина")
    await send(va, f"братчина пригласить {vb}")
    await send(vb, "братчина принять приглашение")
    await send(va, f"братчина пригласить {vc}")
    await send(vc, "братчина принять приглашение")
    clan = await db.get_member_clan(va)

    # 0. Инлайн-кнопки сбора маршрутизируются через алиасы.
    assert game_main.norm("⚔ Ратный сбор") == "братчина сбор"
    assert game_main.norm("⚔ Вступить войском") == "сбор в бой"
    assert game_main.norm("⚔ Создать сбор") == "сбор создать"
    assert game_main.norm("🚫 Отменить сбор") == "сбор отмена"
    print("0. инлайн-кнопки сбора маршрутизируются: OK")

    # 1. Создание сбора по координатам (глава), войско главы в сборе.
    out = await send(va, "сбор 50 60")
    assert "Ратный сбор" in out and "Точка: (50, 60)" in out, out
    rally = await db.get_rally(clan["id"])
    assert rally is not None and rally["x"] == 50 and rally["y"] == 60
    assert await db.get_army(va) == {}, "войско главы ушло в сбор"
    print("1. сбор создан у (50,60), войско главы в сборе: OK")

    # 2. Дружинник вступает войском; повторный вход отклоняется.
    out = await send(vc, "сбор в бой")
    assert "воинов" in out, out
    rally = await db.get_rally(clan["id"])
    assert len(rally["contributions"]) == 2
    out = await send(vc, "сбор в бой")
    assert "уже участвуешь" in out, out
    assert await db.get_army(vc) == {}, "повторное вступление не должно списать войско дважды"
    print("2. дружинник вступил, повтор отклонён: OK")

    # 3. Дружинник не может отменить; глава отменяет с возвратом войска.
    out = await send(vc, "сбор отмена")
    assert "не можешь" in out or "не может" in out, out
    assert await db.get_rally(clan["id"]) is not None
    game_main._notification_last_sent.clear()  # сброс антиспама уведомлений
    out = await send(va, "сбор отмена")
    assert await db.get_rally(clan["id"]) is None
    assert sum((await db.get_army(va)).values()) == 80
    assert sum((await db.get_army(vc)).values()) == 50
    notifs = await db.get_notifications(va)
    assert any("отменён" in r["text"] for r in notifs), "нет уведомления об отмене"
    print("3. отмена главой вернула войско (80 и 50): OK")

    # 4. Бой на точке: дружина бьёт вражеский город.
    await db.save_resources(vd, {"gold": 1000, "wood": 0, "grain": 0,
                                 "stone": 0, "iron": 0})
    gold_enemy = (await db.get_player(vd))["gold"]
    # Войско списывается у участников, как делает create_rally_cmd.
    await db.add_army(va, "melee", -80)
    await db.add_army(vc, "melee", -50)
    await db.create_rally(clan["id"], va, 50, 60, int(time.time()) - 1, {"melee": 80})
    await db.join_rally(clan["id"], vc, {"melee": 50})
    due = await db.pop_due_rallies(int(time.time()))
    assert len(due) == 1
    game_main._notification_last_sent.clear()  # сброс антиспама уведомлений
    await game_main.resolve_rally(due[0])
    fresh = await db.get_player(vd)
    assert fresh["gold"] < gold_enemy, "враг должен потерять казну"
    # Дружина возвращается домой обратным маршем, а добыча едет с обозом
    # каждого участника и сдаётся по прибытии — доводим марши до конца.
    from game.sweepers import _process_march
    for rm in await db.finish_marches_due(int(time.time()) + 10 ** 9):
        await _process_march(rm)
    returned = sum((await db.get_army(va)).values()) + sum((await db.get_army(vc)).values())
    assert 60 <= returned <= 130, returned
    loot_va = await db.get_notifications(va)
    assert any("Ратный сбор ударил" in r["text"] for r in loot_va)
    # 10% добычи сбора ушло в казну братчины (200 золота → 12 + 7 = 19).
    treas = await db.get_clan(clan["id"])
    assert treas["gold"] == 19, dict(treas)
    print(f"4. бой на точке: враг потерял {gold_enemy - fresh['gold']} золота, "
          f"дружина вернулась ({returned} воинов), казна +19: OK")

    # 5. Сбор на город союзной братчины запрещён.
    await db.create_clan(vd, "Враги-Союзники")
    tclan = await db.get_member_clan(vd)
    await db.set_diplomacy(clan["id"], tclan["id"], "alliance", va)
    before = sum((await db.get_army(va)).values())
    await db.add_army(va, "melee", 80)
    eve = await db.get_player(vd)
    out = await send(va, f"сбор {eve['map_x']} {eve['map_y']}")
    assert "союзной братчины" in out, out
    assert await db.get_rally(clan["id"]) is None, "сбор на союзника не должен создаться"
    assert sum((await db.get_army(va)).values()) == before + 80, "войско не должно уйти в сбор"
    # Предупреждение видно и в экране сбора.
    out2 = await send(va, "братчина сбор")
    assert "На город союзной братчины сбор объявить нельзя" in out2, out2
    print("5. сбор на союзную братчину запрещён, экран сбора это показывает: OK")

    await reset([va, vb, vc, vd])
    print("\nТЕСТ РАТНОГО СБОРА ПРОЙДЕН")


asyncio.run(main())
