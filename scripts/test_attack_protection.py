"""Щит молодого города и дневные лимиты городских ударов.

Щит считается по возрасту цели: новый город нельзя штурмовать, грабить,
брать за полоном и в налёт, а подмога и разведка открыты. Сверху лежат
дневные лимиты на каждый вид удара отдельно, чтобы один город не фармили
десятком походов.
"""
import asyncio
import json
import os
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import aiosqlite

import config
import db
import main as game_main
from game import military
from screens import rally as rally_mod


class Msg:
    def __init__(self, vk_id, text=""):
        self.from_id = str(vk_id)
        self.text = text
        self.answers = []
        self.answers_kwargs = []

    async def answer(self, text, **kwargs):
        self.answers.append(text)
        self.answers_kwargs.append(kwargs)


def last_labels(message):
    kb = message.answers_kwargs[-1].get("keyboard") if message.answers_kwargs else ""
    try:
        data = json.loads(kb)
    except (TypeError, ValueError):
        return []
    return [b.get("action", {}).get("label", "")
            for row in data.get("buttons", []) for b in row]


async def age_city(vk, days=3):
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute(
            "UPDATE players SET created_at=datetime('now', ?) WHERE vk_id=?",
            ("-{} days".format(days), vk),
        )
        await d.commit()


async def clear_attacks(vk):
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("DELETE FROM marches WHERE vk_id=?", (vk,))
        await d.execute("DELETE FROM raid_log")
        await d.commit()


async def reset(*vks):
    async with aiosqlite.connect(db.DB_PATH) as d:
        for t in ("players", "buildings", "armies", "marches", "raid_log",
                  "notifications", "battle_history", "clan_members"):
            for vk in vks:
                await d.execute(f"DELETE FROM {t} WHERE vk_id=?", (vk,))
        await d.execute("DELETE FROM clans")
        await d.execute("DELETE FROM rallies")
        await d.commit()


async def make_pair(va, vb, ax=20, ay=20, bx=22, by=22):
    await reset(va, vb)
    await db.create_player(va, "Атакующий", "polyane")
    await db.set_coords(va, ax, ay)
    await db.create_player(vb, "Молодой", "polyane")
    await db.set_coords(vb, bx, by)
    await db.set_army(va, {"melee": 100})


async def attempt(va, vb, kind, x=22, y=22):
    await db.set_army(va, {"melee": 100})
    msg = Msg(va)
    player = dict(await db.get_player(va))
    await game_main.try_attack(msg, player, x, y, march_kind=kind, full=True)
    return " ".join(msg.answers), await db.get_marches(va)


async def main():
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_attack_protection.db")
    await db.init_db()
    now = int(time.time())

    # 1. Щит — по возрасту города, а не по возрасту нападающего.
    assert military.protection_left("2020-01-01 00:00:00", now) == 0
    assert military.protection_left("2999-01-01 00:00:00", now) == \
        config.NEWBIE_PROTECTION_HOURS * 3600
    assert military.can_attack("2020-01-01 00:00:00", now)
    assert not military.can_attack("2999-01-01 00:00:00", now)
    async with aiosqlite.connect(db.DB_PATH) as d:
        cur = await d.execute("PRAGMA table_info(raid_log)")
        columns = {row[1] for row in await cur.fetchall()}
    assert "kind" in columns, columns
    print("1. щит считается по возрасту, у журнала ударов есть вид: OK")

    va, vb = 999881, 999882
    await make_pair(va, vb)

    # 2. Молодой город не берут ни походом, ни налётом, ни грабежом, ни полоном.
    for kind in ("attack", "raid", "rob", "slaves"):
        text, marches = await attempt(va, vb, kind)
        assert "под защитой" in text, (kind, text)
        assert marches == [], (kind, marches)
    print("2. щит закрывает поход, налёт, грабёж и полон: OK")

    # 2a. Подмога — не удар: она молодому городу разрешена.
    await db.set_army(va, {"melee": 100})
    msg = Msg(va)
    await game_main.try_attack(msg, dict(await db.get_player(va)), 22, 22,
                               march_kind="reinforce", full=True)
    assert await db.get_march(va) is not None, msg.answers
    await clear_attacks(va)
    print("2a. подмога молодому городу идёт: OK")

    # 3. Карточка и планировщик говорят о щите и не предлагают удар.
    msg = Msg(va)
    await game_main.show_city_card(msg, dict(await db.get_player(va)), 22, 22)
    text = "\n".join(msg.answers)
    labels = last_labels(msg)
    assert "Молодой город" in text and "под защитой" in text, text
    assert not any("Атаковать" in label for label in labels), labels

    msg = Msg(va)
    await game_main.show_attack_planner(msg, dict(await db.get_player(va)), 22, 22)
    text = "\n".join(msg.answers)
    labels = last_labels(msg)
    assert "Молодой город" in text and "под защитой" in text, text
    assert not any(word in label for label in labels
                   for word in ("Поход", "Грабёж", "Рабы")), labels
    assert any("Разведать" in label for label in labels), labels
    print("3. карточка и планировщик показывают щит: OK")

    # 4. Щит спадает — поход идёт.
    await age_city(vb)
    text, marches = await attempt(va, vb, "attack")
    assert "под защитой" not in text and marches, (text, marches)
    await clear_attacks(va)
    print("4. состарившийся город снова можно штурмовать: OK")

    # 5. Дневной лимит — на каждый вид удара свой.
    for kind, limit in (("attack", config.ATTACK_MAX_PER_DAY),
                        ("raid", config.RAID_MAX_PER_DAY),
                        ("rob", config.ROB_MAX_PER_DAY),
                        ("slaves", config.SLAVE_MAX_PER_DAY)):
        await clear_attacks(va)
        for i in range(limit):
            text, marches = await attempt(va, vb, kind)
            assert "за сутки" not in text, (kind, i, text)
            assert marches, (kind, i, text)
        text, marches = await attempt(va, vb, kind)
        assert "за сутки" in text, (kind, text)
        assert await db.count_recent_raids(va, 22, 22, 24 * 3600, kind=kind) == limit
    print("5. лимиты похода, налёта, грабежа и полона считаются раздельно: OK")

    # 6. Вид удара в журнале не смешивается: грабёж не съедает лимит полона.
    await clear_attacks(va)
    await db.log_raid(va, vb, 22, 22, kind="rob")
    await db.log_raid(va, vb, 22, 22, kind="slaves")
    assert await db.count_recent_raids(va, 22, 22, 24 * 3600, kind="rob") == 1
    assert await db.count_recent_raids(va, 22, 22, 24 * 3600, kind="slaves") == 1
    assert await db.count_recent_raids(va, 22, 22, 24 * 3600) == 2
    print("6. журнал различает виды удара: OK")

    # 7. Город основали заново, пока рать шла: щит нового города держит.
    await clear_attacks(va)
    await age_city(vb)
    text, marches = await attempt(va, vb, "attack")
    assert marches, text
    march = marches[0]
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("UPDATE players SET created_at=datetime('now') WHERE vk_id=?", (vb,))
        await d.execute("UPDATE marches SET created_at=created_at-5 WHERE id=?", (march["id"],))
        await d.commit()
    march = (await db.get_marches(va))[0]
    await game_main.resolve_march(march)
    assert sum((await db.get_army(va)).values()) >= 100, await db.get_army(va)
    notes = [r["text"] for r in await db.get_notifications(va)]
    assert any("под защитой" in n for n in notes), notes
    print("7. новый город на месте старого не бьют с дороги: OK")

    # 8. Сбор братчины на молодой город не объявляют.
    vca, vcb = 999883, 999884
    await reset(vca, vcb)
    await db.create_player(vca, "Воевода", "polyane")
    await db.set_coords(vca, 40, 40)
    await db.create_player(vcb, "Новый", "polyane")
    await db.set_coords(vcb, 42, 42)
    await db.set_army(vca, {"melee": 100})
    clan_id = await db.create_clan(vca, "Щит")
    clan = await db.get_member_clan(vca)
    assert clan_id and clan
    msg = Msg(vca)
    await rally_mod.create_rally_cmd(msg, dict(await db.get_player(vca)), clan, 42, 42)
    text = " ".join(msg.answers)
    assert "под защитой" in text, text
    assert await db.get_rally(clan_id) is None
    print("8. ратный сбор на молодой город не объявляется: OK")

    await reset(va, vb, vca, vcb)
    print("\nТЕСТ ЩИТА И ЛИМИТОВ ПРОЙДЕН")


asyncio.run(main())
