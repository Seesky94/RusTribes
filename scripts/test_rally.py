"""Ратный сбор братчины: создание, вступление войском, отмена, бой на точке.

Сбор собирается настоящими маршами (kind="rally"): рать сначала идёт к точке,
в дружину входит по прибытии, а срок выступления не может захлопнуться раньше
прихода своих. Здесь это и проверяется — от создания до удара по городу.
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


async def deliver_marches():
    """Доводит все наряженные марши до места и разрешает их."""
    from game.sweepers import _process_march
    for march in await db.finish_marches_due(int(time.time()) + 10 ** 9):
        await _process_march(march)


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
    # Щит молодого города проверяется отдельно; здесь нужен обычный сбор.
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("UPDATE players SET created_at=datetime('now','-3 days') WHERE vk_id=?", (vd,))
        await d.commit()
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
    assert game_main.norm("⚔ Выступить сейчас") == "сбор выступить"
    assert game_main.norm("⚔ Создать сбор") == "сбор создать"
    assert game_main.norm("🚫 Отменить сбор") == "сбор отмена"
    print("0. инлайн-кнопки сбора маршрутизируются: OK")

    # 1. Создание сбора: рать главы уходит к точке маршем, а не телепортом.
    out = await send(va, "сбор 50 60")
    assert "Ратный сбор" in out and "Точка: (50, 60)" in out, out
    rally = await db.get_rally(clan["id"])
    assert rally is not None and rally["x"] == 50 and rally["y"] == 60
    assert rally["contributions"] == [], "в дружину раньше времени никто не входит"
    assert await db.get_army(va) == {}, "войско главы ушло в поход"
    marching = await db.get_rally_marches(clan["id"])
    assert len(marching) == 1 and marching[0]["army"]["melee"] == 80, marching
    assert rally["arrive_at"] >= marching[0]["ready_at"] - 1, \
        "окно сбора не может закрыться раньше прихода своей рати"
    print("1. сбор создан у (50,60), рать главы идёт маршем: OK")

    # 2. Дружинник вступает войском — тоже маршем; повторный вход отклоняется.
    out = await send(vc, "сбор в бой")
    assert "воинов" in out, out
    marching = await db.get_rally_marches(clan["id"])
    assert len(marching) == 2 and sum(m["army"]["melee"] for m in marching) == 130, marching
    assert await db.get_rally(clan["id"]) is not None, "пока рати в пути, сбор на месте"
    out = await send(vc, "сбор в бой")
    assert "уже идёт" in out, out
    assert await db.get_army(vc) == {}, "повторное вступление не должно списать войско дважды"
    print("2. дружинник выступил к точке, повтор отклонён: OK")

    # 3. Приход в сбор: рати входят в дружину, а участники узнают, кто зашёл.
    await deliver_marches()
    rally = await db.get_rally(clan["id"])
    assert len(rally["contributions"]) == 2, rally["contributions"]
    assert sorted(sum(c["army"].values()) for c in rally["contributions"]) == [50, 80]
    notifs = await db.get_notifications(va)
    assert any("прибыл в ратный сбор" in r["text"] for r in notifs), \
        "участники не узнали, кто ещё зашёл"
    print("3. рати пришли в сбор, участники получили весть: OK")

    # 4. Дружинник не может отменить; глава отменяет с возвратом войска.
    out = await send(vc, "сбор отмена")
    assert "ведёт чин" in out, out
    assert await db.get_rally(clan["id"]) is not None
    game_main._notification_last_sent.clear()  # сброс антиспама уведомлений
    out = await send(va, "сбор отмена")
    assert await db.get_rally(clan["id"]) is None
    assert sum((await db.get_army(va)).values()) == 80
    assert sum((await db.get_army(vc)).values()) == 50
    assert await db.get_rally_marches(clan["id"]) == []
    notifs = await db.get_notifications(va)
    assert any("отменён" in r["text"] for r in notifs), "нет уведомления об отмене"
    print("4. отмена главой вернула войско (80 и 50): OK")

    # 5. Бой на точке: дружина бьёт вражеский город.
    await db.save_resources(vd, {"gold": 1000, "wood": 0, "grain": 0,
                                 "stone": 0, "iron": 0})
    gold_enemy = (await db.get_player(vd))["gold"]
    await send(va, "сбор 50 60")
    await send(vc, "сбор в бой")
    await deliver_marches()
    await db.set_rally_arrive_at(clan["id"], int(time.time()) - 1)
    due = await db.pop_due_rallies(int(time.time()))
    assert len(due) == 1
    game_main._notification_last_sent.clear()  # сброс антиспама уведомлений
    await game_main.resolve_rally(due[0])
    fresh = await db.get_player(vd)
    assert fresh["gold"] < gold_enemy, "враг должен потерять казну"
    # Дружина возвращается домой обратным маршем, а добыча едет с обозом
    # каждого участника и сдаётся по прибытии — доводим марши до конца.
    await deliver_marches()
    returned = sum((await db.get_army(va)).values()) + sum((await db.get_army(vc)).values())
    assert 60 <= returned <= 130, returned
    loot_va = await db.get_notifications(va)
    assert any("Ратный сбор ударил" in r["text"] for r in loot_va)
    # 10% добычи сбора ушло в казну братчины (200 золота → 12 + 7 = 19).
    treas = await db.get_clan(clan["id"])
    assert treas["gold"] == 19, dict(treas)
    print(f"5. бой на точке: враг потерял {gold_enemy - fresh['gold']} золота, "
          f"дружина вернулась ({returned} воинов), казна +19: OK")

    # 6. Сбор на город союзной братчины запрещён.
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
    print("6. сбор на союзную братчину запрещён, экран сбора это показывает: OK")

    await reset([va, vb, vc, vd])
    print("\nТЕСТ РАТНОГО СБОРА ПРОЙДЕН")


asyncio.run(main())
