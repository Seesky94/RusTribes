"""Live regression test: multiple quests completed in ONE tick grant ALL rewards.

Drives the REAL VK button flow:
1. Player starts TWO constructions through the actual buttons
   (Двор дровосека via строительство→2→1, Клети via строительство→3→2).
2. Both finish in the background; ONE «меню» press fires the tick that
   advances the quest chain by two steps — both rewards granted exactly once.
3. A repeated advance (the same fresh player) must NOT double-grant.
4. The spear quest needs the Дружинный двор and hiring: the yard is built
   through the real buttons and 5 spears are hired on top of the starter squad.
5. Scout quest (проведи первую разведку) — through the real «исследовать»
   button and the background scout finisher — grants its reward too.
"""
import asyncio
import os
import sys
import tempfile
import time

import aiosqlite

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import db  # noqa: E402
import main  # noqa: E402
from game import quests  # noqa: E402

# Изолированная БД: иначе тик может уйти в оффлайн-добычу (MAX_OFFLINE_HOURS)
# по живой казне и награда квеста «утопит» сверх проверки.
db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_quest_multi.db")


class FakeMsg:
    def __init__(self, vk, text):
        self.sent = []
        self.text = text
        self.from_id = vk

    async def answer(self, text, keyboard=None):
        self.sent.append(text)


async def press(vk, text):
    msg = FakeMsg(vk, text)
    await main.route_message(msg)
    return msg.sent


async def finish_all_constructions(vk):
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute(
            "UPDATE buildings SET ready_at = 1 WHERE vk_id = ? AND ready_at IS NOT NULL",
            (vk,),
        )
        await d.commit()


async def main_async():
    await db.init_db()
    vk = 9997200 + int(time.time()) % 1000
    try:
        await db.create_player(vk, "TestMultiQuest", "polyane")
        await db.set_coords(vk, 50, 50)  # онбординг назначает координаты сам
        await db.set_menu(vk, "menu")

        # 1. Две стройки через реальные кнопки: Двор дровосека и Клети.
        out = await press(vk, "строительство")
        out = await press(vk, "2")  # Добывающие
        out = await press(vk, "1")  # Двор дровосека
        out = await press(vk, "🏗 Улучшить Двор дровосека")
        joined = "\n".join(out)
        assert "строится до ур. 1" in joined, joined

        out = await press(vk, "строительство")
        out = await press(vk, "3")  # Общие
        out = await press(vk, "2")  # Клети
        out = await press(vk, "🏗 Улучшить Клети")
        joined = "\n".join(out)
        assert "строится до ур. 1" in joined, joined
        print("1. Две стройки через кнопки: OK")

        # 2. Обе завершились в фоне; одно нажатие «меню» — 2 квеста разом.
        await finish_all_constructions(vk)
        gold0 = dict(await db.get_player(vk))["gold"]
        wood0 = dict(await db.get_player(vk))["wood"]
        out = await press(vk, "меню")
        joined = "\n".join(out)
        assert "Поручение выполнено" in joined, joined
        assert "Построй Двор дровосека" in joined, joined
        assert "Возведи Клети-амбары" in joined, joined
        after = dict(await db.get_player(vk))
        assert after["gold"] == gold0 + 100, (gold0, after["gold"])   # Двор
        assert after["wood"] == wood0 + 150, (wood0, after["wood"])   # Клети
        assert int(after["quest_step"]) == 2, after["quest_step"]
        print("2. Один тик — два квеста, обе награды получены (шаг=2): OK")

        # 3. Повторный advance со свежим игроком не удваивает.
        player2 = dict(await db.get_player(vk))
        step2, done2 = await quests.advance(
            player2,
            await db.get_levels(vk),
            await db.get_army(vk),
            await db.get_sciences(vk),
            len(await db.get_estates(vk)),
            player2["expeditions_done"] or 0,
            player2.get("scouts_done") or 0,
        )
        assert not done2, done2
        assert step2 == 2, step2
        after2 = dict(await db.get_player(vk))
        assert after2["gold"] == after["gold"], (after2["gold"], after["gold"])
        print("3. Повторный advance не удваивает награды: OK")

        # 4. Гильдия разведчиков кнопками (строительство → 5 Гильдии → 2).
        out = await press(vk, "строительство")
        out = await press(vk, "5")  # Гильдии
        out = await press(vk, "2")  # Гильдия разведчиков
        out = await press(vk, "🏗 Улучшить Гильдия разведчиков")
        joined = "\n".join(out)
        assert "строится до ур. 1" in joined, joined
        await finish_all_constructions(vk)
        out = await press(vk, "меню")
        joined = "\n".join(out)
        assert "Построй Гильдию разведчиков" in joined, joined
        print("4. Гильдия разведчиков через кнопки (квест №3): OK")

        # 5. Дружинный двор кнопками (строительство → 4 Военные → 1) и наём
        #    5 копий живой командой: стартового ополчения для поручения мало.
        out = await press(vk, "строительство")
        out = await press(vk, "4")  # Военные
        out = await press(vk, "1")  # Дружинный двор
        out = await press(vk, "🏗 Улучшить Дружинный двор")
        joined = "\n".join(out)
        assert "строится до ур. 1" in joined, joined
        await finish_all_constructions(vk)
        spear_title = quests.QUESTS[3]["title"]
        out = await press(vk, "меню")
        assert "Поручение выполнено: {}".format(spear_title) not in "\n".join(out), out
        out = await press(vk, "нанять пехота 5")
        joined = "\n".join(out)
        assert "Найм начат" in joined, joined
        rows = await db.finish_trainings_due(int(time.time()) + 10 ** 4)
        assert any(r[0] == vk for r in rows), rows
        out = await press(vk, "меню")
        joined = "\n".join(out)
        assert spear_title in joined, joined
        army = await db.get_army(vk)
        assert army.get("melee", 0) >= quests.SPEARS_TOTAL, army
        assert int(dict(await db.get_player(vk))["quest_step"]) == 4, \
            dict(await db.get_player(vk))["quest_step"]
        print("5. Дружинный двор и наём 5 копий сверх ополчения (квест №4): OK")

        # 6. Разведка через реальную команду «разведка X Y» → scouts_done.
        out = await press(vk, "разведка 50 55")
        joined = "\n".join(out)
        assert "взлетели" in joined, joined
        async with aiosqlite.connect(db.DB_PATH) as d:
            await d.execute("UPDATE scouts SET ready_at = 1 WHERE vk_id = ?", (vk,))
            await d.commit()
        rows = await db.finish_scouts_due(int(time.time()))
        assert any(r[0] == vk for r in rows), rows
        out = await press(vk, "меню")
        joined = "\n".join(out)
        assert "Проведи первую разведку" in joined, joined
        scouted = dict(await db.get_player(vk)).get("scouts_done") or 0
        assert scouted >= 1, scouted
        print("6. Разведка «разведка 50 55» засчитана (квест №5): OK")

        print("\nТЕСТ МУЛЬТИ-КВЕСТОВ ПРОЙДЕН")
    finally:
        async with aiosqlite.connect(db.DB_PATH) as d:
            await d.execute("DELETE FROM players WHERE vk_id=?", (vk,))
            await d.execute("DELETE FROM buildings WHERE vk_id=?", (vk,))
            await d.execute("DELETE FROM armies WHERE vk_id=?", (vk,))
            await d.execute("DELETE FROM notifications WHERE vk_id=?", (vk,))
            await d.execute("DELETE FROM scouts WHERE vk_id=?", (vk,))
            await d.commit()


if __name__ == "__main__":
    asyncio.run(main_async())
