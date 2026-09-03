"""Дипломатия братчин: союзы блокируют нападения, война даёт бонус атаки."""
import asyncio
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
        for t in ("players", "buildings", "armies", "sciences", "clan_members", "notifications", "marches"):
            for vk in vks:
                await d.execute(f"DELETE FROM {t} WHERE vk_id=?", (vk,))
        await d.execute("DELETE FROM clans")
        await d.execute("DELETE FROM clan_diplomacy")
        await d.commit()


async def main():
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_diplomacy.db")
    await db.init_db()
    va, vb = 999091, 999092
    await reset([va, vb])
    await db.create_player(va, "Глава Медведей", "polyane")
    await db.create_player(vb, "Глава Волков", "polyane")
    await db.set_coords(va, 20, 20)
    await db.set_coords(vb, 22, 22)
    # Убрать стартовый отряд, чтобы считать силу точно (100 пехоты = 250).
    async with aiosqlite.connect(db.DB_PATH) as d:
        for vk in (va, vb):
            await d.execute("DELETE FROM armies WHERE vk_id=?", (vk,))
        await d.commit()

    # 1. Создание двух братчин.
    await send(va, "братчина создать Медведи")
    await send(vb, "братчина создать Волки")
    clan_a = await db.get_member_clan(va)
    clan_b = await db.get_member_clan(vb)
    assert clan_a and clan_b and clan_a["id"] != clan_b["id"]
    print("1. братчины «Медведи» и «Волки» созданы: OK")

    # 2. Предложение союза и его принятие.
    out = await send(va, "братчина союз Волки")
    assert "отправлено" in out, out
    rel = await db.get_diplomacy(clan_a["id"], clan_b["id"])
    assert rel and rel["kind"] == "alliance_request" and rel["requested_by"] == clan_a["id"]
    out = await send(vb, "братчина союз принять Медведи")
    assert "Союз с «Медведи»" in out, out
    rel = await db.get_diplomacy(clan_a["id"], clan_b["id"])
    assert rel["kind"] == "alliance"
    print("2. союз: предложение → принятие: OK")

    # 3. Союзники не нападают друг на друга.
    await db.add_army(va, "melee", 100)
    await db.add_army(vb, "melee", 1)
    out = await send(va, "братчина союз Волки")  # повторное предложение — уже союз
    assert "уже союз" in out, out
    m = Msg(va, "атака 22 22")
    player = game_main._as_dict(await db.get_player(va))
    await game_main.try_attack(m, player, 22, 22, march_kind="attack", full=True)
    assert "союзная братчина" in " ".join(m.answers), m.answers
    assert await db.get_march(va) is None, "поход на союзника не должен стартовать"
    print("3. нападение на союзника заблокировано: OK")

    # 3a. Карточка города союзника показывает статус.
    m = Msg(va, "")
    await game_main.show_city_card(m, game_main._as_dict(await db.get_player(va)), 22, 22)
    text = " ".join(m.answers)
    assert "🤝 Союзная братчина «Волки» — нападать нельзя!" in text, text
    print("3a. карточка города союзника показывает союз: OK")

    # 3b. Грабёж города союзника и захват его владения заблокированы.
    await db.add_estate(vb, "kop", 2, 25, 25)
    m = Msg(va, "грабёж 22 22 всей армией")
    await game_main.route_message(m)
    text = " ".join(m.answers)
    assert "союзная братчина" in text, text
    assert await db.get_march(va) is None, "грабёж союзника не должен стартовать"
    m = Msg(va, "")
    await game_main.handle_estate_capture(m, game_main._as_dict(await db.get_player(va)), 25, 25, full=True)
    text = " ".join(m.answers)
    assert "союзной братчины" in text, text
    assert await db.get_march(va) is None, "захват владения союзника не должен стартовать"
    print("3b. грабёж и захват владения союзника заблокированы: OK")

    # 4. Война: поход разрешён, атака усилена (+15%).
    out = await send(vb, "братчина война Медведи")
    assert "Война с «Медведи»" in out, out
    rel = await db.get_diplomacy(clan_a["id"], clan_b["id"])
    assert rel["kind"] == "war"
    m = Msg(va, "атака 22 22")
    player = game_main._as_dict(await db.get_player(va))
    await game_main.try_attack(m, player, 22, 22, march_kind="attack", full=True)
    march = await db.get_march(va)
    assert march is not None, "во время войны поход должен стартовать"
    game_main._notification_last_sent.clear()  # сброс антиспама уведомлений
    await game_main.resolve_march(march)
    texts = " ".join(r["text"] for r in await db.get_notifications(va))
    assert "Наши силы: 288" in texts, texts  # 250 × 1.15, округление в новом отчёте
    assert config.WAR_ATTACK_BONUS == 1.15
    print("4. война: поход идёт, атака 250 → 287.5 (+15%): OK")

    # 4a. Карточка города врага показывает войну и бонус атаки.
    m = Msg(va, "")
    await game_main.show_city_card(m, game_main._as_dict(await db.get_player(va)), 22, 22)
    text = " ".join(m.answers)
    assert "🔥 Война с братчиной «Волки» — атака усилена на +15%!" in text, text
    m = Msg(va, "")
    await game_main.show_attack_planner(m, game_main._as_dict(await db.get_player(va)), 22, 22)
    text = " ".join(m.answers)
    assert "🔥 Война с братчиной: сила атаки ×1.15" in text, text
    # 4b. Во время войны захват владения вражеской братчины разрешён.
    # Рать вернулась из похода (обратный марш) — освобождаем войско.
    for rm in await db.finish_marches_due(int(time.time()) + 10 ** 9):
        for slot, cnt in rm["army"].items():
            if cnt:
                await db.add_army(rm["vk_id"], slot, cnt)
    m = Msg(va, "")
    await game_main.handle_estate_capture(m, game_main._as_dict(await db.get_player(va)), 25, 25, full=True)
    text = " ".join(m.answers)
    assert "выступил на захват" in text, text
    assert await db.get_march(va) is not None, "во время войны захват владения должен идти"
    print("4b. во время войны захват владения врага разрешён: OK")

    print("4a. карточка врага показывает войну и бонус: OK")

    # 5. Мир снимает отношения.
    out = await send(va, "братчина мир Волки")
    assert "нет ни союзов, ни войн" in out, out
    assert await db.get_diplomacy(clan_a["id"], clan_b["id"]) is None
    print("5. мир: отношения сняты: OK")

    await reset([va, vb])
    print("\nТЕСТ ДИПЛОМАТИИ ПРОЙДЕН")


asyncio.run(main())
