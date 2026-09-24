"""Казна братчины: взносы (включая серебро), выдача участникам, свитки для всех."""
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
        for t in ("players", "buildings", "armies", "sciences", "clan_members", "notifications", "buffs"):
            for vk in vks:
                await d.execute(f"DELETE FROM {t} WHERE vk_id=?", (vk,))
        await d.execute("DELETE FROM clans")
        await d.execute("DELETE FROM clan_diplomacy")
        await d.commit()


async def main():
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_treasury.db")
    await db.init_db()
    va, vb, vc, vd = 999101, 999102, 999103, 999104
    await reset([va, vb, vc, vd])
    for vk, name in ((va, "Глава"), (vb, "Старшина"), (vc, "Дружинник"), (vd, "Чужой")):
        await db.create_player(vk, name, "polyane")
        await db.set_coords(vk, 20 + vk % 10, 30)
    async with aiosqlite.connect(db.DB_PATH) as d:
        # Серебра с запасом: свиток урожая стоит 15 (цены подняты 18.09).
        await d.execute("UPDATE players SET silver = 50 WHERE vk_id=?", (va,))
        await d.commit()
    await send(va, "братчина создать Дружина")
    await send(va, f"братчина пригласить {vb}")
    await send(vb, "братчина принять приглашение")
    await send(va, f"братчина пригласить {vc}")
    await send(vc, "братчина принять приглашение")
    await send(va, f"братчина назначить {vb} старшина")
    clan = await db.get_member_clan(va)
    assert clan is not None

    # 1. Взносы: золото, дерево и серебро попадают в казну.
    await send(va, "братчина взнос золото 100")
    await send(va, "братчина взнос дерево 100")
    await send(va, "братчина взнос серебро 30")
    treas = await db.get_clan(clan["id"])
    assert treas["gold"] == 100 and treas["wood"] == 100 and treas["silver"] == 30, dict(treas)
    print(f"1. взносы (золото 100, дерево 100, серебро 30) в казне: OK")

    # 2. Выдача участнику старшиной.
    out = await send(vb, f"братчина выдать {vc} дерево 50")
    assert "Дерево: 50" in out, out  # казна перерисована: 100 − 50
    treas = await db.get_clan(clan["id"])
    assert treas["wood"] == 50, dict(treas)
    p = await db.get_player(vc)
    assert p["wood"] >= 850, p["wood"]  # стартовые 800 + 50
    print("2. старшина выдал 50 дерева дружиннику: OK")

    # 3. Дружинник не может выдавать.
    out = await send(vc, f"братчина выдать {va} золото 10")
    assert "ведёт чин" in out.lower(), out
    print("3. дружинник не распоряжается казной: OK")

    # 4. Выдача не члену братчины отклоняется; нехватка казны отклоняется.
    out = await send(vb, f"братчина выдать {vd} дерево 10")
    assert "не в твоей братчине" in out, out
    out = await send(vb, f"братчина выдать {vc} дерево 9999")
    assert "не хватает" in out, out
    print("4. выдача чужому и сверх казны отклонена: OK")

    # 5. Свиток для всех за серебро казны.
    from game.scrolls import SCROLLS as _SCROLLS
    _harvest = next(s for s in _SCROLLS if s.code == "harvest")
    out = await send(vb, "братчина свиток 1")  # Свиток урожая, цена из game/scrolls
    assert "активирован" in out and "3 участников" in out, out
    treas = await db.get_clan(clan["id"])
    assert treas["silver"] == 30 - _harvest.cost, dict(treas)
    now = int(time.time())
    for vk in (va, vb, vc):
        assert (await db.get_buff_until(vk, "harvest") or 0) > now, vk
    print(f"5. свиток урожая куплен казной для всех (серебро 30 → {30 - _harvest.cost}): OK")

    # 6. Повторная покупка: у всех уже действует, серебро не тратится.
    out = await send(vb, "братчина свиток 1")
    assert "уже действует" in out, out
    treas = await db.get_clan(clan["id"])
    assert treas["silver"] == 30 - _harvest.cost, dict(treas)
    print("6. повторная покупка не тратит серебро: OK")

    # 7. Десятина с грабежа: 10% уходит в казну братчины, остальное игроку.
    p = await db.get_player(va)
    gold_before = p["gold"]
    tithe, _left = await db.apply_robbery_loot(va, {"gold": 100, "wood": 50})
    assert tithe == {"gold": 10, "wood": 5}, tithe
    treas = await db.get_clan(clan["id"])
    assert treas["gold"] == 110 and treas["wood"] == 55, dict(treas)
    p = await db.get_player(va)
    assert p["gold"] == gold_before + 90, p["gold"]
    print("7. десятина 10% с добычи уходит в казну братчины: OK")

    # 8. Вне братчины добыча достаётся игроку целиком.
    p = await db.get_player(vd)
    gold_before = p["gold"]
    t, _left = await db.apply_robbery_loot(vd, {"gold": 100})
    assert t == {}, t
    p = await db.get_player(vd)
    assert p["gold"] == gold_before + 100, p["gold"]
    print("8. вне братчины десятина не взимается: OK")

    # 9. Журнал казны фиксирует все операции с именами, а десятина — сырьём
    #    в записях, но в самый журнал построчно не идёт: её показывает сводка.
    log = await db.get_treasury_log(clan["id"])
    kinds = [r["kind"] for r in log]
    assert "donate" in kinds and "payout" in kinds and "scroll" in kinds and "tithe" in kinds, kinds
    donate = [r for r in log if r["kind"] == "donate" and r["resource"] == "silver"][0]
    assert donate["actor_name"] == "Глава", donate
    payout = [r for r in log if r["kind"] == "payout"][0]
    assert payout["actor_name"] == "Старшина" and payout["target_name"] == "Дружинник", payout
    tithe_gold = [r for r in log if r["kind"] == "tithe" and r["resource"] == "gold"][0]
    assert tithe_gold["amount"] == 10, tithe_gold
    ops = await db.get_treasury_ops(clan["id"])
    kinds = [r["kind"] for r in ops]
    assert "tithe" not in kinds and "donate" in kinds and "payout" in kinds, kinds
    out = await send(va, "братчина история")
    assert "Журнал казны" in out and "внёс" in out and "выдал" in out, out[:400]
    print("9. журнал казны: взносы и выдачи сразу, десятина — не построчно: OK")

    # 10. Десятина свёрнута по суткам: три грабежа за день — одна строка с суммой,
    #     а не четыре записи на каждый род каждого грабежа.
    await db.apply_robbery_loot(va, {"gold": 40, "wood": 20})
    await db.apply_robbery_loot(va, {"gold": 60, "wood": 30})
    days = await db.get_clan_tithe_days(clan["id"])
    today_gold = sum(int(r["total"]) for r in days
                     if int(r["vk_id"]) == va and r["resource"] == "gold")
    assert today_gold == 20, (today_gold, days)  # 10 + 4 + 6 с трёх грабежей
    out = await send(va, "братчина история")
    block = out.split("Десятина с добычи")[1]
    assert "сегодня · Глава: Золото +20, Дерево +10" in block, block[:300]
    assert block.count("• ") == 1, block  # одна строка на день и игрока
    assert "принёс десятину" not in out, out[:400]
    print("10. десятина сведена по суткам: одна строка на день и игрока: OK")

    # 11. Старая десятина уходит по сроку из game/janitor, а свежая и всё
    #     важное (вклады, выдачи, свитки) остаются при любом возрасте.
    from game import janitor
    now = int(time.time())
    cutoff = janitor.tithe_cutoff()
    async with aiosqlite.connect(db.DB_PATH) as d:
        for ts, kind in ((cutoff - 86400, "tithe"), (now - 3600, "tithe"),
                         (cutoff - 86400, "donate")):
            await d.execute(
                "INSERT INTO clan_treasury_log (clan_id, ts, kind, vk_id, resource, amount)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                (clan["id"], ts, kind, va, "gold", 7))
        await d.commit()
    assert await db.prune_treasury_tithe(cutoff, apply=False) == 1
    assert await db.prune_treasury_tithe(cutoff) == 1
    assert await db.prune_treasury_tithe(cutoff) == 0, "старая десятина осталась"
    left = await db.get_treasury_log(clan["id"], limit=200)
    tithes = [r for r in left if r["kind"] == "tithe"]
    assert tithes and all(int(r["ts"]) >= cutoff for r in tithes), tithes
    old_donates = [r for r in left if r["kind"] == "donate" and int(r["ts"]) < cutoff]
    assert old_donates, "срок снёс старый вклад — вклады хранятся всегда"
    print("11. старая десятина уходит по сроку, вклады остаются: OK")

    await reset([va, vb, vc, vd])
    print("\nТЕСТ КАЗНЫ БРАТЧИНЫ ПРОЙДЕН")


asyncio.run(main())
