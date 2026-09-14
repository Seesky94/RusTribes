# -*- coding: utf-8 -*-
"""Детерминированное распределение при ратном сборе на Архикурган.

Боевой движок случаен, поэтому доли потерь, урона и добычи проверяются
на чистых функциях с точными числами: сумма списанного по слотам всегда
ровно равна потерям боя, никто не теряет больше, чем выставил, а остаток
делится честно (largest remainder), а не «всё последнему».
"""
import asyncio
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import aiosqlite

import db
from game.archkurgan import split_rally_losses


def _check_share_distribution() -> None:
    # Двое ведут мечников поровну (500+500), орда убила 1:
    # раньше каждый терял минимум одного — списывалось 2 при потере 1.
    armies = [{"melee": 500, "carrier": 10}, {"melee": 500}]
    got = split_rally_losses(armies, {"melee": 1})
    total = sum(sum(g.values()) for g in got)
    assert total == 1, (got, total)  # ровно одна потеря, а не две
    assert got[0]["melee"] + got[1]["melee"] == 1, got

    # Неравные доли: потери делятся пропорционально вкладу.
    armies2 = [{"melee": 900}, {"melee": 100}]
    got2 = split_rally_losses(armies2, {"melee": 10})
    assert got2[0]["melee"] == 9 and got2[1]["melee"] == 1, got2
    assert got2[0]["melee"] + got2[1]["melee"] == 10, got2

    # Остаток от деления уходит «самому дробному», сумма всегда сходится,
    # никто не теряет больше выставленного.
    import random
    for _ in range(200):
        n = random.randint(2, 5)
        w = [random.randint(1, 500) for _ in range(n)]
        lost = random.randint(1, sum(w))
        armies3 = [{"melee": cnt} for cnt in w]  # все ведут общий слот
        got3 = split_rally_losses(armies3, {"melee": lost})
        total3 = 0
        for i, army in enumerate(armies3):
            me = got3[i].get("melee", 0)
            assert 0 <= me <= army["melee"], (i, me, army)
            total3 += me
        assert total3 == lost, (w, lost, got3, total3)
    print("доли потерь: ровно потери боя, без перерасхода, остаток честный: OK")


async def _rally_damage_split() -> None:
    # Сквозной сценарий: двое бьют почти мёртвую орду одним сбором.
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_rally_split.db")
    await db.init_db()
    va, vb = 999930, 999931
    for vk, name in ((va, "Глава"), (vb, "Дружинник")):
        p = await db.get_player(vk)
        if p is None:
            await db.create_player(vk, name, "polyane")
        await db.set_coords(vk, 50, 50)
        await db.add_army(vk, "melee", 3000)
    await db.save_resources(va, {"gold": 0, "wood": 0, "grain": 0, "stone": 0, "iron": 0})
    await db.save_resources(vb, {"gold": 0, "wood": 0, "grain": 0, "stone": 0, "iron": 0})
    from screens.commands import norm
    import main as game_main

    class Msg:
        def __init__(self, vk_id, text=""):
            self.from_id = str(vk_id)
            self.text = text
            self.answers = []

        async def answer(self, text, **kwargs):
            self.answers.append(text)

    async def send(vk, text):
        m = Msg(vk, text)
        await game_main.route_message(m)
        return " ".join(m.answers)

    await send(va, "братчина создать Дружина")
    await send(va, "братчина пригласить {}".format(vb))
    await send(vb, "братчина принять приглашение")
    clan = await db.get_member_clan(va)
    assert clan
    # Орда активна, почти мертва.
    from game.archkurgan import ArchkurganState
    import time
    state = ArchkurganState()
    state.alive = True
    state.spawn_time = time.time() - 86400
    state.grace_end = time.time() - 100
    state.remaining_army = {"arch_inf": 50}
    state.arch_power = 5000
    state.escalation = 1.0
    from dataclasses import asdict
    await db.set_arch_kurgan_state(asdict(state))

    await send(va, "сбор архикурган")
    await send(vb, "сбор в бой")
    # Рати идут к орде маршем и входят в дружину только по прибытии.
    from game.sweepers import _process_march
    for march in await db.finish_marches_due(int(time.time()) + 10 ** 9):
        await _process_march(march)
    r = await db.get_arch_rally(clan["id"])
    assert len(r["contributions"]) == 2, r["contributions"]
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("UPDATE arch_rallies SET arrive_at=? WHERE clan_id=?",
                        (int(time.time()) - 1, clan["id"]))
        await d.commit()
    due = await db.pop_due_arch_rallies(int(time.time()))
    from game.sweepers import _resolve_arch_rally
    await _resolve_arch_rally(due[0])
    raw = await db.get_arch_kurgan_state()
    dmg = raw["player_damage"]
    da, db_ = dmg.get(str(va), 0), dmg.get(str(vb), 0)
    # Обе рати равны (3000+3000 мечников) — урон орде делится поровну,
    # и суммарный вклад не превышает истреблённого числа воинов орды.
    assert da > 0 and db_ > 0, dmg
    assert abs(da - db_) <= 1, (da, db_)
    dealt = 50 - sum((raw["remaining_army"] or {}).values())
    assert da + db_ == dealt, (da, db_, dealt, raw["remaining_army"])
    assert raw["player_attack_cd"].get(str(va)) and raw["player_attack_cd"].get(str(vb))
    print("сквозной сбор: урон {} истреблённой орды разделён поровну ({} + {}), кулдауны есть: OK".format(
        dealt, da, db_))


def _lint():
    # Не даём вернуться старому циклу с max(1, ...) в _resolve_arch_rally.
    src = open("game/sweepers.py", encoding="utf-8").read()
    assert "max(1, int(lost * my" not in src, "старое распределение потерь вернулось"
    assert "split_rally_losses" in src


def main():
    _check_share_distribution()
    asyncio.run(_rally_damage_split())
    _lint()
    print("\nТЕСТ РАСПРЕДЕЛЕНИЯ РАТНОГО СБОРА ПРОЙДЕН")


main()