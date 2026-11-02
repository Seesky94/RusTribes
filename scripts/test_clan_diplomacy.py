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
        self.answers_kwargs = []

    async def answer(self, text, **kwargs):
        self.answers.append(text)
        self.answers_kwargs.append(kwargs)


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
    # Щит молодого города проверяется отдельно; здесь важна дипломатия.
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("UPDATE players SET created_at=datetime('now','-3 days') WHERE vk_id=?", (vb,))
        await d.commit()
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

    # 3-подм. Подмога союзнику — разрешена.
    m = Msg(va, "")
    await game_main.try_reinforce(m, game_main._as_dict(await db.get_player(va)), 22, 22, full=True)
    assert await db.get_march(va) is not None, "подмога союзнику должна идти"
    await db.finish_marches_due(int(time.time()) + 10 ** 9)
    # Рать вернулась в город (гарнизон разобрали) — вернём войско вручную.
    await db.add_army(va, "melee", 100)
    print("3-подм. подмога союзнику разрешена: OK")

    # 3-своя. Атака на город своей братчины — тоже блокирована.
    # Членство одно на игрока: чтобы оказаться в чужой братчине, сначала выходим.
    await db.leave_clan(va)
    await db.join_clan(va, clan_b["id"])
    m = Msg(va, "")
    await game_main.try_attack(m, game_main._as_dict(await db.get_player(va)), 22, 22, march_kind="attack", full=True)
    text = " ".join(m.answers)
    assert "городище твоей братчины" in text, text
    assert await db.get_march(va) is None, "поход на свою братчину не должен стартовать"
    await db.leave_clan(va)
    await db.join_clan(va, clan_a["id"])  # возвращаемся в свою братчину (союз сохранён)
    await db.set_clan_role(va, "leader")  # join_clan не восстанавливает роль главы
    print("3-своя. атака на свою братчину заблокирована: OK")

    # 3a. Карточка города союзника — мирная: атака и разведка недоступны, подмога на месте.
    m = Msg(va, "")
    await game_main.show_city_card(m, game_main._as_dict(await db.get_player(va)), 22, 22)
    text = " ".join(m.answers)
    assert "союзной братчины «Волки»" in text, text
    # Хвост-пересказ «С союзниками не воюют» снят 11.10: имя города уже сказало,
    # чей он. Сторож держит именно отсутствие — иначе он вернётся молча.
    assert "С союзниками не воюют" not in text, text
    kb = getattr(m, "keyboard", None) or (m.answers_kwargs[-1].get("keyboard") if m.answers_kwargs else "")
    kb_txt = str(kb)
    assert "Атаковать" not in kb_txt and "Разведать" not in kb_txt, kb_txt
    assert "\\u041f\\u043e\\u0434\\u043c\\u043e\\u0433\\u0430" in kb_txt, kb_txt  # «Подмога» в json-escape
    print("3a. карточка города союзника мирная (подмога вместо атаки): OK")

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
    # Сила нападения считается в единой боевой мере (живучесть боевых родов),
    # поэтому ждём её же с военным множителем, а не прежнее число по голому удару.
    from game.estates import attack_measure
    expected = round(attack_measure({"melee": 100}, set()) * config.WAR_ATTACK_BONUS)
    assert f"Наши силы: {expected}" in texts, texts
    assert config.WAR_ATTACK_BONUS == 1.15
    print(f"4. война: поход идёт, боевой множитель на месте (сила {expected}): OK")

    # 4a. Карточка города врага и планировщик говорят факт войны — без цифр:
    # множитель живёт в движке, а игроку в карточке нужно знать, что он на войне.
    for screen, call in (("карточка города", game_main.show_city_card),
                         ("планировщик", game_main.show_attack_planner)):
        m = Msg(va, "")
        await call(m, game_main._as_dict(await db.get_player(va)), 22, 22)
        text = " ".join(m.answers)
        assert "🔥 Война с братчиной «Волки»" in text, (screen, text)
        assert "×1.15" not in text and "+15%" not in text, (screen, text)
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

    print("4a. карточка врага говорит о войне без цифр: OK")

    # 5. Мир снимает отношения.
    out = await send(va, "братчина мир Волки")
    assert "нет ни союзов, ни войн" in out, out
    assert await db.get_diplomacy(clan_a["id"], clan_b["id"]) is None
    print("5. мир: отношения сняты: OK")

    await reset([va, vb])
    print("\nТЕСТ ДИПЛОМАТИИ ПРОЙДЕН")


asyncio.run(main())
