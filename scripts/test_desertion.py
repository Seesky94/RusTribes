"""Сторож: верность рати — видимая мера недоплаты, и по ней уходит войско.

Раньше уход двигал невидимый дробный счётчик, и игрок не мог понять, почему и
когда рать начнёт расходиться. Теперь у рати есть верность (`game/loyalty`):
она тает от недоплаты жалования, возвращается от выплат, выше безопасной черты
уходить некому, ниже — рать расходится долей, растущей с каждым очком.

Проверяем три вещи: сам счёт меры (по часам, а не по тикам), её видимость
(«Армия», профиль, весть в чате и в «Вестях») и то, что рать тает и
останавливается тогда, когда обещает мера.

Гоняем настоящим тиком — тем же, что отвечает в чате и в «Вестях». Боевые рода
взяты потому, что жалование золотом есть только у них: обозник получает зерном,
а голод войско не выгоняет (снят 29.08 и не возвращается) — это тоже сторожим.
"""
import asyncio
import json
import os
import sys
import tempfile
import time

import aiosqlite

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import db  # noqa: E402
import main  # noqa: E402
from game import loyalty  # noqa: E402
from game import tick  # noqa: E402
from game.balance import (DESERTION_MAX_PER_HOUR, LOYALTY_FALL_PER_HOUR,  # noqa: E402
                          LOYALTY_MAX, LOYALTY_RISE_PER_HOUR, LOYALTY_SAFE)
from game.sweepers import _bg_tick_player  # noqa: E402

db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_desertion.db")

RATE = 0.025            # доля рати в час на дне верности
FALL = 6.0              # сколько снимает час полной недоплаты
RISE = 4.0              # сколько возвращает час полной выплаты


class FakeMsg:
    def __init__(self, vk, text):
        self.sent = []
        self.answers = []
        self.text = text
        self.from_id = vk

    async def answer(self, text, keyboard=None):
        self.sent.append(text)
        self.answers.append(text)


async def press(vk, text):
    msg = FakeMsg(vk, text)
    await main.route_message(msg)
    return "\n".join(msg.sent)


async def set_state(vk, army: dict, gold: float = 0.0, hours: float = 1.0,
                    grain: float = 5000.0, loyalty_value: float | None = None):
    """Ставит рать, казну, давность тика и верность — ровно то, что проверяем."""
    # Стартовый отряд новичка убираем: в проверке должна стоять ровно та рать,
    # что назначена, иначе числа не сходятся.
    await db.set_army(vk, army)
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute(
            "UPDATE players SET gold = ?, grain = ?, last_tick = ? WHERE vk_id = ?",
            (gold, grain, int(time.time() - hours * 3600), vk))
        if loyalty_value is not None:
            await d.execute("UPDATE players SET loyalty = ? WHERE vk_id = ?",
                            (loyalty_value, vk))
        await d.commit()


async def make_player(vk, army: dict, gold: float = 0.0, hours: float = 1.0,
                      grain: float = 5000.0, loyalty_value: float | None = None):
    """Игрок с назначенной ратью, казной, давностью тика и верностью."""
    await db.create_player(vk, "TestDesert", "polyane")
    await db.set_coords(vk, 40, 40)
    await db.set_menu(vk, "menu")
    await set_state(vk, army, gold, hours, grain, loyalty_value)


async def set_loyalty(vk, value: float):
    """Верность кладём прямо в базу: так проверяем уход по мере, а не по часу."""
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("UPDATE players SET loyalty = ? WHERE vk_id = ?", (value, vk))
        await d.commit()


async def loyalty_of(vk) -> float:
    fresh = await db.get_player(vk)
    return float(fresh["loyalty"])


async def run_tick(vk, hours: float = 1.0):
    """Тик ровно за назначенный срок: ставим last_tick и крутим collect."""
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("UPDATE players SET last_tick = ? WHERE vk_id = ?",
                        (int(time.time() - hours * 3600), vk))
        await d.commit()
    player = await db.get_player(vk)
    return await tick.collect(dict(player))


async def frac_of(vk) -> dict:
    player = dict(await db.get_player(vk))
    return json.loads(player["res_frac"] or "{}")


async def cleanup(vks):
    async with aiosqlite.connect(db.DB_PATH) as d:
        for vk in vks:
            for t in ("players", "buildings", "armies", "notifications",
                      "res_log", "sciences", "estates"):
                await d.execute("DELETE FROM {} WHERE vk_id=?".format(t), (vk,))
            await d.execute("DELETE FROM garrisons WHERE owner_vk_id=?", (vk,))
        await d.commit()


async def main_async():
    await db.init_db()
    base = 9998800
    vks = [base + i for i in range(9)]
    try:
        # 1. Устав верности: числа и слова. Ступени нижней границей вниз.
        assert (LOYALTY_MAX, LOYALTY_SAFE) == (100.0, 45.0), LOYALTY_MAX
        assert abs(DESERTION_MAX_PER_HOUR - RATE) < 1e-9, DESERTION_MAX_PER_HOUR
        assert abs(LOYALTY_FALL_PER_HOUR - FALL) < 1e-9, LOYALTY_FALL_PER_HOUR
        assert abs(LOYALTY_RISE_PER_HOUR - RISE) < 1e-9, LOYALTY_RISE_PER_HOUR
        assert [loyalty.loyalty_word(v) for v in (100, 90, 89, 70, 69, 45, 44, 15, 14, 0)] == \
            ["верна", "верна", "твёрда", "твёрда", "ропщет", "ропщет",
             "готова разойтись", "готова разойтись", "не удержать", "не удержать"]
        assert loyalty.loyalty_text(61.7) == "61", loyalty.loyalty_text(61.7)
        # Слова ступеней на экран не идут: их дело — решить, когда о перемене
        # сказать (14.10). Мера показывается числом и только им.
        assert loyalty.loyalty_text(100) == "100" and loyalty.loyalty_text(0) == "0"
        assert loyalty.from_player({}) == 100.0 and loyalty.from_player({"loyalty": -5}) == 0.0
        print("1. устав: 100 — верна, 45 — черта, 0 — не удержать: OK")

        # 2. Счёт меры: недоплата снимает, выплата возвращает, границы держат.
        assert loyalty.next_loyalty(100, 1.0, 1) == 100 - FALL
        assert loyalty.next_loyalty(50, 0.0, 1) == 50 + RISE
        # Равновесие: недоплата в 40% держит верность на месте (RISE/FALL+RISE).
        assert loyalty.next_loyalty(50, RISE / (RISE + FALL), 10) == 50.0
        assert loyalty.next_loyalty(10, 1.0, 100) == 0.0        # ниже нуля не падает
        assert loyalty.next_loyalty(90, 0.0, 100) == 100.0      # выше сотни не растёт
        assert loyalty.next_loyalty(42, 1.0, 0) == 42.0         # нулевой срок — та же
        print("2. час недоплаты −{}, час выплаты +{}, недоплата 40% — на месте: OK".format(
            int(FALL), int(RISE)))

        # 3. Уход растёт с падением верности и начинается за чертой.
        assert loyalty.desertion_rate(LOYALTY_SAFE) == 0.0
        assert loyalty.desertion_rate(0) == RATE
        assert loyalty.desertion_rate(30) < loyalty.desertion_rate(15) < loyalty.desertion_rate(0)
        assert loyalty.desertion_note(1000, 50) == "", "выше черты уходить некому"
        assert loyalty.desertion_note(1000, 0) == "уходит около 25 в час"
        assert loyalty.desertion_note(3000, 0) == "уходит около 75 в час"
        print("3. уход: за чертой 0, на дне {}% рати в час: OK".format(int(RATE * 100)))

        # 4. Доля недобранного воина копится — счёт не зависит от частоты тиков.
        #    3000 воинов на дне верности: 2,5% в час — это 75 за час.
        quota, carry = loyalty.desertion_over(0, 0, 3000, 1.0)
        assert (quota, carry) == (75, 0.0), (quota, carry)
        total, carry = 0, 0.0
        for _ in range(10):
            n, carry = loyalty.desertion_over(0, 0, 3000, 0.1, carry)
            total += n
        assert total == 75, (total, carry)   # десять тиков по шесть минут — те же 75
        # Долгий тик идёт по часам: верность 30 → 78 за сутки — уходит по дороге,
        # а не по одному краю. Час за часом она 30→34→38→…→78, и доля берётся по
        # середине каждого часа: 32 (2,1 воина), 36 (1,0), 40 (0,3), 44 (0,01),
        # дальше выше черты — итого 3, а не 0 по последнему очку и не 33 по
        # первому.
        quota, _ = loyalty.desertion_over(30, 78, 1000, 12.0)
        assert quota == 3, quota
        quota_single, _ = loyalty.desertion_over(30, 30, 1000, 12.0)
        assert quota_single > quota, (quota_single, quota)
        print("4. доля копится: час = 75, десять дробных тиков = 75; дорога 30→78 — 3: OK")

        # 5. Полная выплата: верность полна, никто не уходит, доли не копится.
        vk = vks[0]
        await make_player(vk, {"melee": 1000}, gold=10 ** 6)
        _, ev = await run_tick(vk)
        assert not ev.get("deserted"), ev
        assert await loyalty_of(vk) == 100.0, await loyalty_of(vk)
        assert (await frac_of(vk)).get("desert") is None, await frac_of(vk)
        assert sum((await db.get_army(vk)).values()) == 1000
        assert ev["loyalty"] == {"old": 100.0, "new": 100.0}, ev["loyalty"]
        print("5. жалование выплачено — верность 100, рать на месте: OK")

        # 6. Голод — не повод уходить: жалование золотом есть, зерна нет.
        vk = vks[1]
        await make_player(vk, {"carrier": 100, "melee": 100}, gold=10 ** 6, grain=0)
        _, ev = await run_tick(vk)
        assert not ev.get("deserted"), ev
        assert sum((await db.get_army(vk)).values()) == 200
        print("6. пустые амбары войско не выгоняют (голод снят): OK")

        # 7. Недоплата снимает верность по часам — и покуда выше черты, никто
        #    не уходит. Сверяем с самим счётом: доля недоплаты берётся из вести.
        vk = vks[2]
        await make_player(vk, {"melee": 1000}, gold=0)
        due = tick.upkeep_per_hour({"melee": 1000})["gold"] * 6
        _, ev = await run_tick(vk, hours=6)
        share = (ev["deserted_gold"] or 0) / due
        expected = LOYALTY_MAX + (RISE - (RISE + FALL) * share) * 6
        now = await loyalty_of(vk)
        assert abs(now - expected) < 0.35, (share, now, expected)
        assert now > LOYALTY_SAFE, (now, share)
        assert not ev.get("deserted"), ("выше черты уходить некому", ev)
        print("7. недоплата {}%: верность {:.0f} — ропщет, но стоит, уход 0: OK".format(
            round(share * 100), now))

        # 8. Верность ниже черты — рать уходит по мере, а не по сегодняшней
        #    недоплате: казна платит сполна, а верность ещё не вернулась.
        vk = vks[3]
        await make_player(vk, {"melee": 1000}, gold=10 ** 6, loyalty_value=0)
        _, ev = await run_tick(vk, hours=1)
        # Верность в этом часу шла с 0 к 4, в середине 2: 2.5% × (43/45)² ≈ 2.28% —
        # 22 воина, а не 25 и не ноль.
        assert sum((ev.get("deserted") or {}).values()) == 22, ev
        assert ev["deserted_loyalty"] == 0, ev
        text = tick.desertion_text(ev["deserted"], ev["deserted_gold"] or 0,
                                   ev["deserted_loyalty"])
        assert "Рать расходится" in text and "верность рати 0" in text, text
        assert "Пехота ×22" in text, text
        assert sum((await db.get_army(vk)).values()) == 978
        assert await loyalty_of(vk) == 4.0, await loyalty_of(vk)
        print("8. выплата при верности 0: «{}»: OK".format(text))

        # 9. Вернули выплату — верность возвращается, и уход прекращается, как
        #    только она пройдёт черту. Потери за дорогу считаем по часам.
        vk = vks[4]
        await make_player(vk, {"melee": 1000}, gold=10 ** 6, loyalty_value=30)
        _, ev = await run_tick(vk, hours=12)
        lost = sum((ev.get("deserted") or {}).values())
        assert lost == 3, (lost, ev)
        assert await loyalty_of(vk) == 78.0, await loyalty_of(vk)
        army_after = sum((await db.get_army(vk)).values())
        assert army_after == 997, army_after
        _, ev2 = await run_tick(vk, hours=1)
        assert not ev2.get("deserted"), ev2
        assert sum((await db.get_army(vk)).values()) == 997
        assert (await frac_of(vk)).get("desert") is None, await frac_of(vk)
        print("9. 30 → 78: по дороге ушло {}, дальше тихо (верность {:.0f}): OK".format(
            lost, await loyalty_of(vk)))

        # 10. Рать, стоящая гарнизоном, расходится там же: вне города она тоже
        #     платит жалование, только половину.
        vk = vks[5]
        await make_player(vk, {}, gold=10 ** 6, loyalty_value=0)
        gid = await db.add_garrison(vk, 41, 41, {"melee": 1000})
        _, ev = await run_tick(vk, hours=1)
        assert ev.get("deserted"), ev
        g = [g for g in await db.get_own_garrisons(vk) if g["id"] == gid][0]
        assert sum(g["army"].values()) == 1000 - sum(ev["deserted"].values()), g["army"]
        print("10. гарнизон тоже платит и тоже расходится: ушло {}: OK".format(
            sum(ev["deserted"].values())))

        # 11. Живой путь: сообщение игрока — весть в чате и перемена ступени,
        #     обе называют меру числом.
        vk = vks[6]
        await make_player(vk, {"melee": 1000}, gold=0, hours=12, loyalty_value=48)
        out = await press(vk, "меню")
        assert "Верность рати" in out, out
        after = await loyalty_of(vk)
        assert after == 0.0, (after, out)           # 48 − 6×12×долю недоплаты — в ноль
        assert "🚩 Верность рати: 0." in out, out
        assert "не удержать" not in out, out        # слова-приписки рядом с мерой нет
        assert "ушло войско" in out.lower() and "Пехота ×" in out, out
        # За сутки падения с 48 до нуля уходит 90 с небольшим — считаем полосой:
        # точное число зависит от прихода золота за час, а он у города свой.
        lost = int(out.split("Пехота ×")[1].split(".")[0])
        assert 85 <= lost <= 95, (lost, out)
        print("11. в чате: «{}» (верность 48 → 0, ушло {}): OK".format(
            out.split("\n")[0], lost))

        # 12. Фоновый задачник говорит то же слово — весть ложится в «Вести».
        await db.clear_notifications(vk)
        # Верность 50 («ропщет») за сутки недоплаты уйдёт на дно — об этом и
        # весть о ступени, и весть об уходе.
        await set_state(vk, {"melee": 1000}, gold=0, hours=12, loyalty_value=50)
        await _bg_tick_player(vk)
        notes = await db.get_notifications(vk)
        joined = "\n".join(n["text"] if hasattr(n, "keys") else str(n) for n in notes)
        assert "🚩 Верность рати: 0." in joined, joined
        assert "не удержать" not in joined, joined
        assert "ушло войско" in joined.lower(), joined
        print("12. в «Вестях» обе вести — о ступени и об уходе: OK")

        # 13. Мера видна на экранах числом и ниже черты — с ценой ухода;
        #     ни слова ступени, ни иной приписки рядом с числом нет.
        from screens.army import send_army_menu
        from screens.profile import send_profile
        vk = vks[7]
        await make_player(vk, {"melee": 1000}, gold=10 ** 6, loyalty_value=50)
        player = dict(await db.get_player(vk))
        msg = FakeMsg(vk, "армия")
        await send_army_menu(msg, player)
        out = "\n".join(msg.sent)
        # Строка меры — ровно число: ни слова ступени, ни иной приписки.
        rows = out.split("\n")
        i = rows.index("🤝 Верность рати:")
        assert rows[i + 1] == "  • 50", rows[i + 1]
        assert "уходит около" not in out, out        # выше черты ухода нет
        for word in ("верна", "твёрда", "ропщет", "готова разойтись", "не удержать"):
            assert word not in out, (word, out)
        await set_loyalty(vk, 10)
        msg = FakeMsg(vk, "армия")
        await send_army_menu(msg, dict(await db.get_player(vk)))
        out = "\n".join(msg.sent)
        assert "  • 10" in out, out
        assert "не удержать" not in out, out
        # Строку ниже черты тоже читает мера, а не слово.
        assert "  • 10\n" in out, out
        # 2,5% × ((45−10)/45)² ≈ 1,5% — тысяча теряет пятнадцать в час.
        assert "  • уходит около 15 в час" in out, out
        await set_loyalty(vk, 50)
        msg = FakeMsg(vk, "профиль")
        await send_profile(msg, dict(await db.get_player(vk)))
        out = "\n".join(msg.sent)
        assert "🤝 Верность рати: 50" in out, out
        assert "ропщет" not in out, out
        print("13. «Армия»: мера числом с ценой ухода; профиль: та же строка: OK")

        # 14. Рать без войска верность не показывает: мерить нечего.
        vk = vks[8]
        await make_player(vk, {}, gold=10 ** 6)
        msg = FakeMsg(vk, "армия")
        await send_army_menu(msg, dict(await db.get_player(vk)))
        assert "Верность рати" not in "\n".join(msg.sent)
        print("14. пустой город о верности молчит: OK")

        print("\nТЕСТ ВЕРНОСТИ РАТИ ПРОЙДЕН")
    finally:
        await cleanup(vks)


asyncio.run(main_async())
