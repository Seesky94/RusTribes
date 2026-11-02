"""Ратный сбор собирается походом: окно, выступление досрочно, тыл и обоз.

Проверяются новые правила:
  * окно сбора задаётся вручную («сбор X Y 20») и не захлопывается раньше
    прихода своей же рати;
  * рати идут к точке маршем — их видно в «Текущих делах» как «Ратный сбор»;
  * «сбор выступить» бьёт, не дожидаясь срока, а опоздавшие поворачивают домой;
  * в сбор идут жрецы, целители и обозники: лекари в бою правда лечат;
  * дальнего участника не ждут бесконечно — его отказ честно объяснён.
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
from game.scouting import VISIBLE_KINDS
from screens import rally as rally_mod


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


async def deliver(now=None):
    """Доводит марши до места: по умолчанию — все назначенные."""
    from game.sweepers import _process_march
    when = int(time.time()) + 10 ** 9 if now is None else int(now)
    for march in await db.finish_marches_due(when):
        await _process_march(march)


async def wipe(vks):
    async with aiosqlite.connect(db.DB_PATH) as d:
        for t in ("players", "buildings", "armies", "sciences", "clan_members",
                  "notifications", "marches", "battle_history"):
            for vk in vks:
                await d.execute(f"DELETE FROM {t} WHERE vk_id=?", (vk,))
        for t in ("rallies", "clans", "clan_diplomacy"):
            await d.execute(f"DELETE FROM {t}")
        await d.commit()


async def main():
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "rally_march.db")
    await db.init_db()
    leader, member, far, enemy = 8811, 8812, 8813, 8899
    await wipe([leader, member, far, enemy])
    await db.create_player(leader, "Вождь", "polyane")
    await db.create_player(member, "Гридь", "polyane")
    await db.create_player(far, "Дальний", "polyane")
    await db.create_player(enemy, "Ворог", "polyane")
    await db.set_coords(leader, 100, 100)
    await db.set_coords(member, 100, 104)
    await db.set_coords(far, 5, 5)
    await db.set_coords(enemy, 100, 105)
    # Щит молодого города проверяется отдельно; здесь нужен обычный сбор.
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("UPDATE players SET created_at=datetime('now','-3 days') WHERE vk_id=?", (enemy,))
        await d.commit()
    clan_id = await db.create_clan(leader, "Марш")
    await db.join_clan(member, clan_id)
    await db.join_clan(far, clan_id)
    await db.set_army(enemy, {"melee": 600})

    player = await db.get_player(leader)
    clan = await db.get_member_clan(leader)

    # 1. Окно сбора: ручное, с разумными пределами, но не короче пути своей рати.
    assert rally_mod._minutes("7") == 7
    assert rally_mod._minutes("999") == rally_mod.RALLY_MAX_MINUTES == 60
    assert rally_mod._minutes("0") == 1
    assert rally_mod._minutes("абракадабра") == rally_mod.RALLY_DEFAULT_MINUTES == 10
    await db.set_army(leader, {"melee": 200})
    army = await db.get_army(leader)
    for raw, minutes in (("3", 3), ("999", 60), ("0", 1)):
        before = int(time.time())
        out = await send(leader, "сбор 100 105 {}".format(raw))
        assert "Ратный сбор" in out and "Точка: (100, 105)" in out, out
        rally = await db.get_rally(clan_id)
        assert rally is not None
        eta = await rally_mod._rally_eta(player, 100, 105, army)
        # Допуск в пару секунд: срок считает сам бой, время идёт своим ходом.
        assert abs(int(rally["arrive_at"]) - max(before + minutes * 60, eta)) <= 3, \
            (raw, rally["arrive_at"], before + minutes * 60, eta)
        assert int(rally["arrive_at"]) >= before + minutes * 60 - 2, \
            "окно сбора не может захлопнуться раньше заданного срока"
        await send(leader, "сбор отмена")
        assert sum((await db.get_army(leader)).values()) == 200
    print("1. окно сбора задаётся вручную, предел 60 мин, не короче пути: OK")

    # 2. Рать идёт к точке походом, и это видно игроку и соседям.
    await send(leader, "сбор 100 105 30")
    marching = await db.get_rally_marches(clan_id)
    assert len(marching) == 1 and marching[0]["army"]["melee"] == 200, marching
    # Рати ратного сбора и сбора на Архикурган не путаются между собой.
    assert await db.get_rally_marches(clan_id, "arch_rally") == [], \
        "рати ратного сбора попали в сбор на Архикурган"
    assert await db.get_rally(clan_id) is not None
    assert sum((await db.get_army(leader)).values()) == 0, "войско ушло в поход"
    tasks = Msg(leader, "текущие дела")
    await game_main.route_message(tasks)
    tasks_text = "\n".join(tasks.answers)
    assert "Ратный сбор" in tasks_text and "рать идёт к точке сбора" in tasks_text, tasks_text
    assert "rally" in VISIBLE_KINDS, "рать сбора должна быть видна в «Походах»"
    await send(leader, "сбор отмена")
    print("2. рать сбора идёт походом и видна в «Текущих делах»: OK")

    # 3. «Выступить сейчас»: не дожидаясь срока, и только для главы/старшины/автора.
    await send(leader, "сбор 100 105 30")
    out = await send(member, "сбор выступить")
    assert "ведёт чин" in out, out
    rally = await db.get_rally(clan_id)
    assert int(rally["arrive_at"]) > int(time.time()) + 60, "сбор не должен ударить по отказу"
    out = await send(leader, "сбор выступить")
    assert "До выступления: 0 с" in out, out
    notifs = await db.get_notifications(leader)
    assert any("выступает сейчас" in r["text"] for r in notifs), [r["text"] for r in notifs]
    rally = await db.get_rally(clan_id)
    assert int(rally["arrive_at"]) <= int(time.time())
    due = await db.pop_due_rallies(int(time.time()))
    assert len(due) == 1, "сбор обязан созреть сразу после досрочного удара"
    # Рать, ещё идущая к точке, узнаёт, что опоздала, и поворачивает домой маршем.
    await deliver()
    assert await db.get_rally_marches(clan_id) == []
    returns = [m for m in await db.get_marches(leader) if m.get("kind") == "return"]
    assert returns, "опоздавшая рать должна идти домой походом, а не телепортом"
    notifs = await db.get_notifications(leader)
    assert any("уже выступил" in r["text"] for r in notifs), [r["text"] for r in notifs]
    await deliver()
    assert sum((await db.get_army(leader)).values()) == 200
    print("3. досрочный удар, права и возврат опоздавших: OK")

    # 4. В сбор идут целители, жрецы и обозники: лекари в бою правда лечат.
    await db.set_army(leader, {"melee": 300, "healer": 40, "carrier": 6, "caster": 3})
    await send(leader, "сбор 100 105 30")
    marching = await db.get_rally_marches(clan_id)
    rode = marching[0]["army"]
    assert rode.get("healer") == 40 and rode.get("carrier") == 6 and rode.get("caster") == 3, rode
    await deliver()
    rally = await db.get_rally(clan_id)
    assert rally is not None and len(rally["contributions"]) == 1
    contributed = rally["contributions"][0]["army"]
    assert contributed.get("healer") == 40 and contributed.get("carrier") == 6, contributed
    game_main._notification_last_sent.clear()
    await game_main.resolve_rally(rally)
    history = await db.get_history(leader)
    battle = next((r for r in history if r["kind"] == "rally"), None)
    assert battle is not None
    # Работу лекарей несёт карточка боя; в разбор идёт распорядок ратей.
    assert "🧭 Расстановка рати:" in (battle.get("full_text") or ""), battle
    notes = [r["text"] for r in await db.get_notifications(leader)]
    assert any("Лекари вернули в строй" in n for n in notes), \
        "лекари сбора не вернули никого в строй — тыл в бой не пошёл"
    await deliver()
    print("4. тыл и обоз идут со сбором, лекари лечат в бою: OK")

    # 5. Дальнего участника не ждут бесконечно: отказ называет причину.
    await db.set_army(leader, {"melee": 200})
    await db.set_army(far, {"melee": 50})
    await send(leader, "сбор 100 105 30")
    out = await send(far, "сбор в бой")
    assert "сбор выступит раньше" in out.lower(), out
    assert all(int(m["vk_id"]) != far for m in await db.get_rally_marches(clan_id)), \
        "дальняя рать не должна вставать в очередь сбора"
    assert sum((await db.get_army(far)).values()) == 50, "войско осталось дома"
    await send(leader, "сбор отмена")
    print("5. дальний участник получает отказ и остаётся дома: OK")

    # 6. Сбор против Архикургана ходит так же: марш к орде и досрочный удар.
    from dataclasses import asdict
    from game.archkurgan import ARCHKURGAN_X, ARCHKURGAN_Y, ArchkurganState
    now = time.time()
    state = ArchkurganState(spawn_time=now - 86400, grace_end=now - 100, arch_power=5000,
                            remaining_army={"arch_inf": 500}, escalation=1.0)
    await db.set_arch_kurgan_state(asdict(state))
    await db.set_army(leader, {"melee": 200, "healer": 30})
    await db.set_army(member, {"melee": 50})
    out = await send(leader, "сбор архикурган")
    assert "Сбор против Архикургана" in out, out
    arch = await db.get_arch_rally(clan_id)
    assert arch is not None and arch["contributions"] == [], "в дружину раньше времени никто не входит"
    road = await db.get_rally_marches(clan_id, "arch_rally")
    assert len(road) == 1 and (road[0]["x"], road[0]["y"]) == (ARCHKURGAN_X, ARCHKURGAN_Y), road
    assert road[0]["army"] == {"melee": 200, "healer": 30}, road[0]["army"]
    assert await db.get_army(leader) == {}, \
        "к орде идёт всё войско — и строй, и тыл"
    assert await db.get_rally_marches(clan_id) == [], "марш к орде не ратный сбор на город"
    out = await send(member, "сбор в бой")
    assert "в пути" in out and "Всего: 280 воинов (280 в пути)" in out, out
    out = await send(member, "сбор выступить")
    assert "ведёт чин" in out, out
    out = await send(leader, "сбор выступить")
    assert "До выступления: 0 с" in out, out
    arch = await db.get_arch_rally(clan_id)
    assert int(arch["arrive_at"]) <= int(time.time())
    due = await db.pop_due_arch_rallies(int(time.time()))
    assert len(due) == 1, "сбор на орду обязан созреть сразу после досрочного удара"
    await deliver()
    assert await db.get_rally_marches(clan_id, "arch_rally") == []
    notifs = await db.get_notifications(leader)
    assert any("уже выступил" in r["text"] for r in notifs), [r["text"] for r in notifs]
    await deliver()
    assert sum((await db.get_army(leader)).values()) == 230
    # Отмена сбора возвращает и тех, кто ещё в пути.
    await send(leader, "сбор архикурган")
    assert sum((await db.get_army(leader)).values()) == 0, "рать ушла к орде"
    game_main._notification_last_sent.clear()
    await send(leader, "сбор отмена")
    assert await db.get_arch_rally(clan_id) is None
    assert sum((await db.get_army(leader)).values()) == 230, "отмена вернула рать домой"
    assert await db.get_rally_marches(clan_id, "arch_rally") == []
    notifs = await db.get_notifications(leader)
    assert any("отменён" in r["text"] for r in notifs), [r["text"] for r in notifs]
    print("6. сбор на Архикурган идёт маршем, бьёт досрочно и отменяется: OK")

    # 7. Приход в сбор: остальные участники узнают, кто зашёл, и сколько их всего.
    await db.set_army(leader, {"melee": 200})
    await db.set_army(member, {"melee": 50})
    await send(leader, "сбор 100 105 30")
    await send(member, "сбор в бой")
    before = int(time.time())
    await deliver(before + 10 ** 9)
    rally = await db.get_rally(clan_id)
    assert rally is not None and len(rally["contributions"]) == 2, rally
    notifs = await db.get_notifications(member)
    assert any("прибыл в ратный сбор" in r["text"] for r in notifs), \
        [r["text"] for r in notifs]
    await send(leader, "сбор отмена")
    await deliver()
    await wipe([leader, member, far, enemy])
    print("7. участники видят, кто прибыл в сбор: OK")

    print("\nТЕСТ ПОХОДНОГО РАТНОГО СБОРА ПРОЙДЕН")


asyncio.run(main())
