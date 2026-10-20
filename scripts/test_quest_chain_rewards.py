"""Сторож: за КАЖДОЕ поручение новичка награда доходит целиком.

Жалоба игрока «не за все поручения даются награды» — про всю цепочку, а не
про одно поручение, а стерегли её до сих пор по частям: `test_quests` — первые
два этапа, `test_quest_multi_rewards` — ещё три. Здесь проходится вся цепочка,
все десять этапов, и после каждого сообщения сверяется, что всякое закрытое
поручение оплачено:

* награда легла в амбары целиком (допуск — доля секунды добычи тика);
* в журнал ресурсов записано ровно обещанное;
* весть называет ту же награду и не жалуется на полные амбары.

Состояние города доводится до условия поручения, а награду выдаёт само
сообщение игрока («меню») — тот же путь, что в чате: ленивый тик зовёт
`quests.advance`, а весть собирает `quests.completed_text`.

Поручения закрываются не по одному на действие: у новичка на руках уже есть
стартовый отряд (`STARTER_ARMY`: 5 пехоты, 6 обозников), а после одного
действия цепочка может отдать сразу два этапа — поэтому ожидание берётся не из
списка, а из самих условий цепочки: сколько поручений готово к выдаче ДО
сообщения, столько наград и должно прийти.

Копейное поручение тут на особом счету: оно должно требовать Дружинный двор и
наём, а не закрываться стартовым ополчением. Первые три сверки — как раз про
это: двор без найма и наём без двора не считаются, и только вместе они
проходят.

Плюс сверка на будущее: у каждого поручения цепочки есть непустая награда, и
каждый её ресурс игрок может прочитать в вести (ресурс вне `RES_TITLES` — это
та же пропажа молча, только по названию).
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
from screens.common import RES_TITLES  # noqa: E402

db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_quest_chain.db")

# Что делаем в городе, чтобы разблокировать очередные поручения: здание до
# уровня, разведка, отряд, поход, владение, наука. Каждое действие обязано
# подвинуть цепочку, иначе оно лишнее (и тест об этом скажет).
ACTIONS = [
    ("building", ("dvor_drovoseka", 1)),   # Построй Двор дровосека
    ("building", ("kleti", 1)),            # Возведи Клети-амбары
    ("building", ("scout_guild", 1)),      # Построй Гильдию разведчиков
    ("hire", ("melee", 5)),               # Дружинный двор + наём 5 копий
    ("scouts", 1),                         # Проведи первую разведку
    ("army", ("ranged", 1)),               # Найми первых стрелков
    ("expeditions", 1),                    # Одолей первый курган
    ("building", ("izby", 2)),             # Расширь избы до 2 уровня
    ("estate", True),                      # Захвати первое внешнее владение
    ("science", True),                     # Построй Капище и изучи знание
]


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
    return "\n".join(msg.sent)


async def act(vk, kind, val, x):
    """Доводит город до условия поручения — тем же состоянием, что и в базе."""
    if kind == "building":
        code, level = val
        async with aiosqlite.connect(db.DB_PATH) as d:
            cur = await d.execute(
                "UPDATE buildings SET level = ?, target_level = NULL, ready_at = NULL"
                " WHERE vk_id = ? AND code = ?", (level, vk, code))
            await d.commit()
        assert cur.rowcount == 1, (vk, code, "здание не заведено игроку")
    elif kind == "army":
        slot, count = val
        await db.add_army(vk, slot, count)
    elif kind == "hire":
        # Двор встаёт под знамя, и с него нанимают копья сверх стартовых.
        await act(vk, "building", ("dvor_druzhiny", 1), x)
        slot, count = val
        await db.add_army(vk, slot, count)
    elif kind in ("scouts", "expeditions"):
        column = "scouts_done" if kind == "scouts" else "expeditions_done"
        async with aiosqlite.connect(db.DB_PATH) as d:
            await d.execute("UPDATE players SET {} = ? WHERE vk_id = ?".format(column),
                            (val, vk))
            await d.commit()
    elif kind == "estate":
        await db.add_estate(vk, "pastbishche", 1, x=60 + x, y=60)
    elif kind == "science":
        await db.learn_science(vk, "voysko1")
    else:
        raise AssertionError("неизвестное условие: {}".format(kind))


async def ready_quests(vk):
    """Поручения, которые город уже выполнил, — ровно по условиям цепочки.

    Тем же входом, каким их видит движок, поэтому ожидание и выдача не могут
    разойтись: тест сверяет не «столько-то наград по списку», а «за каждое
    готовое поручение заплачено».
    """
    player = dict(await db.get_player(vk))
    levels = await db.get_levels(vk)
    army = await db.get_army(vk)
    sciences = await db.get_sciences(vk)
    estates = await db.get_estates(vk)
    step = player["quest_step"] or 0
    out = []
    for i in range(len(quests.QUESTS) + 1):
        idx = step + i
        if idx >= len(quests.QUESTS):
            break
        q = quests.QUESTS[idx]
        if not q["check"](levels, army, sciences, len(estates),
                          player["expeditions_done"] or 0,
                          player.get("scouts_done") or 0):
            break
        out.append(q)
    return out


async def newest_quest_log(vk, resource):
    rows = [r for r in await db.get_res_log(vk, limit=80) if r["kind"] == "quest"]
    for r in rows:                      # журнал идёт новыми записями вперёд
        if r["resource"] == resource:
            return r
    return None


async def main_async():
    await db.init_db()

    # Сверка на будущее: у каждого поручения есть награда, и её видно в вести.
    for q in quests.QUESTS:
        assert q.get("reward"), "поручение без награды: {}".format(q["title"])
        for res, amount in q["reward"].items():
            assert res in RES_TITLES, (q["title"], res)
            assert amount > 0, (q["title"], res, amount)
    print("0. у всех {0} поручений награда с читаемым именем: OK".format(
        len(quests.QUESTS)))

    # Копейное поручение не закрывается стартовым отрядом. На старом коде, где
    # считались любые пять копий, эти сверки падают — сторож сторожит именно
    # тот случай: этап проходил даром и ничему не учил.
    # Ищем его по названию, а не по номеру: перестановка цепочки не должна
    # превращать сверку в ложную тревогу.
    spear = next(q for q in quests.QUESTS if "копий" in q["title"])
    yard_off = {"dvor_druzhiny": {"level": 0}}
    yard_on = {"dvor_druzhiny": {"level": 1}}
    assert spear["check"](yard_off, {"melee": quests.SPEARS_TOTAL},
                          set(), 0, 0, 0) is False, "без Дружинного двора хватило копий"
    assert spear["check"](yard_on, {"melee": quests.STARTER_SPEARS},
                          set(), 0, 0, 0) is False, "стартового ополчения хватило"
    assert spear["check"](yard_on, {"melee": quests.SPEARS_TOTAL},
                          set(), 0, 0, 0) is True, "двор и наём поручение не закрыли"
    print("1. «{}» требует Дружинный двор и наём в {} копий: OK".format(
        spear["title"], quests.SPEARS_TOTAL))

    vk = 9998400 + int(time.time()) % 100
    try:
        await db.create_player(vk, "TestQuestChain", "polyane")
        await db.set_coords(vk, 50, 50)
        await db.set_menu(vk, "menu")
        start = dict(await db.get_player(vk))
        assert await ready_quests(vk) == [], "цепочка выдаёт награду с порога"
        print("2. на пустом городе ни одно поручение ещё не выполнено: OK")

        paid = []                       # что уже сверено: (заголовок, награда)
        for i, (kind, val) in enumerate(ACTIONS):
            await act(vk, kind, val, i)
            expected = await ready_quests(vk)
            assert expected, "действие не подвинуло цепочку: {}".format(kind)
            before = dict(await db.get_player(vk))
            # Тик не должен успеть накопить добычу: сверяем награды, а не её.
            async with aiosqlite.connect(db.DB_PATH) as d:
                await d.execute("UPDATE players SET last_tick = ? WHERE vk_id = ?",
                                (int(time.time()), vk))
                await d.commit()
            out = await press(vk, "меню")
            after = dict(await db.get_player(vk))

            step_before = int(before["quest_step"])
            assert int(after["quest_step"]) == step_before + len(expected), \
                ([q["title"] for q in expected], before["quest_step"],
                 after["quest_step"])
            assert out.count("Поручение выполнено") == len(expected), (out, expected)
            assert "Амбары полны" not in out, out

            for q in expected:
                reward_str = ", ".join("{} +{}".format(RES_TITLES[r], a)
                                       for r, a in q["reward"].items())
                assert "Награда: {}".format(reward_str) in out, (q["title"], out)
                for res, amount in q["reward"].items():
                    delta = after[res] - before[res]
                    # Допуск — доля секунды добычи тика, а не недостача.
                    assert amount <= delta < amount + 0.5, \
                        (q["title"], res, before[res], after[res])
                paid.append(q)
            # Журнал помнит за каждое поручение ровно обещанное.
            last = {}
            for q in expected:
                for res, amount in q["reward"].items():
                    last[res] = (amount, q["title"])
            for res, (amount, title) in last.items():
                row = await newest_quest_log(vk, res)
                assert row is not None, (title, res)
                assert int(row["amount"]) == amount, (title, row)
            print("{}. {} — награда выдана целиком ({})".format(
                i + 3, ", ".join(q["title"] for q in expected),
                "+".join(str(v) for q in expected for v in q["reward"].values())))

        # Итог: вся цепочка пройдена, и сумма наград сходится с амбарами.
        assert [q["title"] for q in paid] == [q["title"] for q in quests.QUESTS], \
            ([q["title"] for q in paid], [q["title"] for q in quests.QUESTS])
        final = dict(await db.get_player(vk))
        assert int(final["quest_step"]) == len(quests.QUESTS), final["quest_step"]
        assert quests.current_task(int(final["quest_step"])) is None
        total = {}
        for q in quests.QUESTS:
            for res, amount in q["reward"].items():
                total[res] = total.get(res, 0) + amount
        for res, amount in total.items():
            got = final[res] - start[res]
            assert amount <= got < amount + 1, (res, start[res], final[res], amount)
        out = await press(vk, "📚 Поручения")
        assert "Все поручения выполнены" in out, out
        print("Итог. Все {0} поручений оплачены, сумма сошлась с амбарами: OK".format(
            len(quests.QUESTS)))

        print("\nТЕСТ НАГРАД ВСЕЙ ЦЕПОЧКИ ПОРУЧЕНИЙ ПРОЙДЕН")
    finally:
        async with aiosqlite.connect(db.DB_PATH) as d:
            for t in ("players", "buildings", "armies", "notifications", "res_log",
                      "estates", "sciences"):
                await d.execute("DELETE FROM {} WHERE vk_id=?".format(t), (vk,))
            await d.commit()


asyncio.run(main_async())
