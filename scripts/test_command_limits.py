# -*- coding: utf-8 -*-
"""Крайние значения команд: чего бот не должен бояться.

Четыре оси, по которым крайние значения кусаются чаще всего, и одно обещание
на каждую:

  * **длина у лимита ВК.** Сообщение длиннее 4096 знаков ВК не принимает —
    игрок не увидит ничего вместо части. Списки растут вместе с делами игрока:
    у владельца 60 владений экран «🏞 Владения» весил больше пяти тысяч знаков.
    Теперь он листается страницами: проверяем, что экран уходит одной вестью,
    каждая весть влезает, а листание показывает все владения по разу;
  * **огромные и отрицательные числа.** Найм, роспуск, продажа, дань, выбор
    состава, окно сбора: ни минусов в казне, ни войска из воздуха;
  * **дикие цены на рынке** (ноль, минус, миллиард, покупка «всего лота» диким
    числом) — лот либо по потолку, либо отказ;
  * **координаты за картой** (мир 200×200): ни падений, ни записей вне мира.

Ещё одна проверка — обратная справке: **каждая команда из перечня верхнего
уровня должна действительно маршрутизироваться**. Перечень — это обещание
«такие команды есть»; после удаления событий в нём остались «обмен принять»,
«дать дань» и прочие умершие команды, и бот отвечал на них «Не понял команду».

Идём через `dispatcher` — тот же путь, что у живого сообщения, вместе с
обёрткой, которая режет длинный ответ на части.
"""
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
import main as M

HUGE = 10 ** 18


class Msg:
    def __init__(self, vk_id, text):
        self.from_id = str(vk_id)
        self.text = text
        self.peer_id = int(vk_id)
        self.answers = []
        # Клавиатуры ответов: экран «Владения» листается кнопками.
        self.keyboards = []

    async def answer(self, text, **kwargs):
        self.answers.append(text or "")
        if kwargs.get("keyboard") is not None:
            self.keyboards.append(kwargs["keyboard"])


async def press(vk, text):
    """Живой проход команды: (ответы, исключение или None)."""
    msg = Msg(vk, text)
    try:
        await M.dispatcher(msg)
    except Exception as exc:
        return msg.answers, exc
    return msg.answers, None


async def fresh(name):
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), name)
    await db.init_db()


async def mk(vk, name="Игрок", x=40, y=40):
    await db.create_player(vk, name, "polyane")
    await db.set_coords(vk, x, y)
    return dict(await db.get_player(vk))


async def sql(query, params=()):
    async with aiosqlite.connect(db.DB_PATH) as d:
        cur = await d.execute(query, params)
        rows = await cur.fetchall()
        await d.commit()
        return rows


async def set_levels(vk, code, level):
    await sql("INSERT OR REPLACE INTO buildings (vk_id, code, level, target_level, ready_at)"
              " VALUES (?, ?, ?, NULL, NULL)", (vk, code, level))


NUMERIC = ("gold", "wood", "grain", "stone", "iron", "silver", "silver_earned",
           "science_points", "population_debt")


async def troubles(vk):
    """Всё, чего у игрока быть не должно: минусы в казне и счётчиках."""
    row = dict(await db.get_player(vk))
    bad = ["{}={}".format(f, row[f]) for f in NUMERIC
           if f in row and row[f] is not None and float(row[f]) < 0]
    for slot, count in await sql("SELECT slot, count FROM armies WHERE vk_id = ?", (vk,)):
        if count < 0:
            bad.append("войско {}={}".format(slot, count))
    return bad


async def army_sum(vk):
    rows = await sql("SELECT count FROM armies WHERE vk_id = ?", (vk,))
    return sum(max(0, r[0]) for r in rows)


# --------------------------------------------------------------------------
# A. Разбиение длинного текста
# --------------------------------------------------------------------------
def check_split_unit():
    from game.textfmt import split_message, MAX_MESSAGE_LEN

    assert split_message("") == [""]
    assert split_message("коротко") == ["коротко"]
    ровно = "а" * MAX_MESSAGE_LEN
    assert split_message(ровно) == [ровно], "текст ровно в лимит должен пройти целиком"
    assert len(split_message(ровно + "б")) == 2

    # По строкам, а не посреди строки: пункт списка не рвётся.
    тексты = ["строка {}".format(i) + " x" * 20 for i in range(30)]
    text = "\n".join(тексты)
    parts = split_message(text, 200)
    assert all(len(p) <= 200 for p in parts), [len(p) for p in parts]
    assert "\n".join(parts) == text, "текст не должен меняться при разбиении"
    assert all(part in "\n".join(parts) for part in тексты)

    # Пустые строки не выбрасываются.
    with_blank = "раз\n\nдва\n\nтри"
    assert "\n".join(split_message(with_blank, 5)) == with_blank

    # Строка, которая сама не влезает, режется жёстко — и ничего не теряется.
    long_line = "я" * 3000 + "\nхвост"
    parts = split_message(long_line, 1000)
    assert all(len(p) <= 1000 for p in parts)
    assert "".join(parts) == long_line.replace("\n", "")

    # Эмодзи не рвётся пополам: Python режет по знакам, а не по байтам.
    emoji = "🎯" * 3000
    parts = split_message(emoji, 1000)
    assert all(len(p) <= 1000 for p in parts)
    assert "".join(parts) == emoji
    print("1. разбиение длинного текста: по строкам, без потерь и без разрезанных эмодзи: OK")


# --------------------------------------------------------------------------
# B. Длинные экраны и уведомления
# --------------------------------------------------------------------------
FAT = 999900


async def seed_fat():
    await fresh("limits_fat.db")
    await mk(FAT, "Многоземельный", x=100, y=100)
    await set_levels(FAT, "scout_guild", 10)
    # Клети — на максимум: амбары держат 90 000 (108 000 с «Житницей»), а тик
    # срезает всё, что выше. Крупные суммы держим ниже потолка, иначе числа
    # в проверках значили бы не то, что мы намерили.
    await set_levels(FAT, "kleti", 10)
    await sql("UPDATE players SET gold=80000, wood=80000, grain=80000,"
              " stone=80000, iron=80000, silver=80000 WHERE vk_id=?", (FAT,))
    from game.buildings import BUILDINGS
    for b in BUILDINGS:
        await set_levels(FAT, b.code, b.max_level)
    from game.sciences import SCIENCES
    for s in SCIENCES:
        await db.learn_science(FAT, s.code)
    from game.estates import ESTATE_TYPES
    for i in range(60):
        et = ESTATE_TYPES[i % len(ESTATE_TYPES)]
        await db.add_estate(FAT, et.code, 1 + i % 3, x=20 + i, y=20,
                            expires_at=int(time.time()) + 86400 * 20)
    for i in range(30):
        await db.add_discovery(FAT, 30 + i, 60, 1 + i % 3)
    from game.heroes import HEROES
    for h in HEROES:
        await db.unlock_hero(FAT, h["code"])
    from game.artefacts import ARTEFACTS
    for a in ARTEFACTS:
        await db.add_artefact(FAT, a.code, 1)
    from game.banners import BANNERS
    for b in BANNERS:
        await db.grant_banner(FAT, b["code"])
    from game.units import UNIT_BY_CODE
    await db.set_army(FAT, {code: 1000 for code in UNIT_BY_CODE})
    kinds = ("attack", "rob", "slaves", "reinforce", "camp_destroy", "return")
    for i in range(12):
        await db.start_march(FAT, 40 + i, 41, {"melee": 100, "carrier": 50},
                             int(time.time()) + 3600 + i, kind=kinds[i % len(kinds)])
    for i in range(6):
        await db.add_garrison(FAT, 20 + i, 20, {"melee": 20})
    for i in range(40):
        await db.add_notification(FAT, "📜 Весть {}. {}".format(i, "слово " * 20))
    await db.create_clan(FAT, "Длинная братчина")
    return await db.get_estates(FAT)


def _next_page_label(keyboard):
    """Подпись кнопки «дальше» из клавиатуры ответа (или None)."""
    import json
    from screens.estates import resolve_estates_page
    if not keyboard:
        return None
    kb = keyboard if isinstance(keyboard, dict) else json.loads(keyboard)
    for row in kb.get("buttons", []):
        for b in row:
            label = b.get("action", {}).get("label", "")
            if label.endswith("▶") and resolve_estates_page(M.norm(label)) is not None:
                return label
    return None


async def _estates_screen(vk, text):
    """Пройти команду и вернуть (ответ экрана владений, метка следующей страницы)."""
    msg = Msg(vk, text)
    await M.dispatcher(msg)
    screens = [a for a in msg.answers if "Внешние владения" in a]
    assert len(screens) == 1, ("экран владений должен уйти одной вестью", msg.answers)
    assert len(screens[0]) <= 4000, (
        "экран {} знаков — ВК такого не примет".format(len(screens[0])))
    return screens[0], _next_page_label(msg.keyboards[-1] if msg.keyboards else None)


async def check_long_screens():
    estates = await seed_fat()
    assert len(estates) == 60, len(estates)

    # Список владений листается страницами: одна команда — одна весть,
    # а все владения игрок видит, пролистав до конца.
    screen, label = await _estates_screen(FAT, "🏞 Владения")
    seen = screen.count("📍 Координаты: (")
    assert seen <= len(estates), seen
    pages = 1
    while label:
        screen, label = await _estates_screen(FAT, label)
        seen += screen.count("📍 Координаты: (")
        pages += 1
        assert pages <= len(estates) + 1, "листание владений зациклилось"
    assert seen == len(estates), ("в ответ не попали все владения: {} из {}".format(
        seen, len(estates)))
    print("2. длинные экраны: «Владения» на 60 дач — {} страницами, "
          "ничего не потеряно: OK".format(pages))

    # Прочие длинные экраны тоже должны помещаться в лимит.
    for cmd in ("инфо", "📜 Вести", "🏆 Списки", "⚔ Найм", "🏅 Достижения", "🧂 Свитки"):
        answers, exc = await press(FAT, cmd)
        assert exc is None, (cmd, exc)
        for a in answers:
            assert len(a) <= 4000, (cmd, len(a))


async def check_notify_parts():
    from game import messaging

    class Api:
        def __init__(self):
            self.sent = []

        async def send(self, **kwargs):
            self.sent.append(kwargs)

    class Bot:
        def __init__(self):
            self.api = type("A", (), {"messages": Api()})()

    real = messaging.bot
    fake = Bot()
    messaging.bot = fake
    # Свипер прогонов молчит в чате (`messaging.SILENT`): здесь мы проверяем
    # именно отправку, но через поддельный VK — настоящий игрок не при делах.
    silent = messaging.SILENT
    messaging.SILENT = False
    try:
        long_text = "\n".join("📜 строка {} — {}".format(i, "слово " * 8) for i in range(200))
        await messaging.notify(999950, long_text, kind="limits_test")
        assert fake.api.messages.sent, "уведомление не ушло вовсе"
        for one in fake.api.messages.sent:
            assert len(one["message"]) <= 4000, len(one["message"])
        assert len(fake.api.messages.sent) > 1, "длинное уведомление должно уехать частями"
        stored = await db.get_notifications(999950, limit=3)
        assert stored and len(stored[0]["text"]) == len(long_text), (
            "в «Вести» должен лечь весь текст, а не обрезок", len(stored[0]["text"]))
    finally:
        messaging.bot = real
        messaging.SILENT = silent
    print("3. уведомление в {} знаков: {} частями, в «Вести» целиком: OK".format(
        len(long_text), len(fake.api.messages.sent)))


# --------------------------------------------------------------------------
# C. Перечень команд верхнего уровня не должен врать
# --------------------------------------------------------------------------
async def check_commands_routed():
    from screens.commands import TOP_LEVEL_COMMANDS
    await seed_fat()
    dead = []
    for cmd in sorted(TOP_LEVEL_COMMANDS):
        answers, exc = await press(FAT, cmd)
        assert exc is None, (cmd, exc)
        if not answers or "Не понял команду" in "\n".join(answers):
            dead.append(cmd)
    assert not dead, ("в перечне команд есть те, которых роутер не знает: {}".format(dead))
    print("4. все {} команд верхнего уровня роутер знает: OK".format(len(TOP_LEVEL_COMMANDS)))


# --------------------------------------------------------------------------
# D. Огромные и отрицательные числа
# --------------------------------------------------------------------------
async def check_wild_numbers():
    await fresh("limits_numbers.db")
    vk, foe = 999920, 999921
    await mk(vk, "Счётчик", x=60, y=60)
    await mk(foe, "Сосед", x=62, y=62)
    await set_levels(vk, "dvor_druzhiny", 5)
    await set_levels(vk, "scout_guild", 5)
    await set_levels(vk, "kleti", 10)
    await sql("UPDATE players SET gold=50000, wood=50000, grain=50000, stone=50000,"
              " iron=50000, silver=50 WHERE vk_id=?", (vk,))
    await db.set_army(vk, {"melee": 500, "carrier": 100, "cavalry": 100})
    await db.add_estate(0, "vyrubka", 1, x=64, y=64,
                        expires_at=int(time.time()) + 86400 * 30)
    await db.add_discovery(vk, 66, 66, 1)

    commands = [
        "нанять пехота {}".format(HUGE),
        "нанять пехота -5",
        "нанять пехота 999999999",
        "нанять пехота 0",
        "распустить пехота -5",
        "распустить пехота 999999",
        "продать {} дерево".format(HUGE),
        "продать -5 дерево",
        "дань 62 62 дерево {}".format(HUGE),
        "дань 62 62 дерево -5",
        "рынок выставить дерево {} 1".format(HUGE),
        "рынок купить 1 {}".format(HUGE),
        "владение захват 64 64 пехота {}".format(HUGE),
        "отправить отряд 66 66 пехота {}".format(HUGE),
        "сбор 62 62 {}".format(HUGE),
        "атаковать архикурган",
    ]
    for cmd in commands:
        army_before = await army_sum(vk)
        answers, exc = await press(vk, cmd)
        assert exc is None, (cmd, exc)
        assert answers, ("на команду никто не ответил: {}".format(cmd))
        assert not await troubles(vk), (cmd, await troubles(vk))
        army_after = await army_sum(vk)
        assert army_after <= army_before, (
            "войско выросло из воздуха: {} → {} ({})".format(army_before, army_after, cmd))
        for a in answers:
            assert len(a) <= 4000, (cmd, len(a))

    # Дикое число в роспуске — это «всё», а не минус.
    left = (await db.get_army(vk)).get("melee", 0)
    answers, exc = await press(vk, "распустить пехота {}".format(HUGE))
    assert exc is None and not await troubles(vk)
    left2 = (await db.get_army(vk)).get("melee", 0)
    assert 0 <= left2 <= left, (left, left2)
    print("5. огромные и отрицательные числа: казна цела, войско не растёт: OK")


# --------------------------------------------------------------------------
# E. Дикие цены на рынке
# --------------------------------------------------------------------------
async def check_market_prices():
    await fresh("limits_market.db")
    seller, buyer = 999930, 999931
    await mk(seller, "Продавец", x=70, y=70)
    await mk(buyer, "Покупатель", x=72, y=72)
    await set_levels(seller, "kleti", 10)
    await set_levels(buyer, "kleti", 10)
    await sql("UPDATE players SET wood=80000, gold=80000 WHERE vk_id=?", (seller,))
    await sql("UPDATE players SET wood=0, gold=80000 WHERE vk_id=?", (buyer,))

    from game.market import market_max_price
    cap = market_max_price("wood")
    for cmd in ("рынок выставить дерево 100 0",
                "рынок выставить дерево 100 -5",
                "рынок выставить дерево 100 {}".format(HUGE),
                "рынок выставить дерево 0 5",
                "рынок выставить дерево -100 5"):
        answers, exc = await press(seller, cmd)
        assert exc is None, (cmd, exc)
        assert answers, cmd
        bad = await sql("SELECT COUNT(*) FROM market_orders WHERE seller_vk_id=?"
                        " AND (price <= 0 OR amount <= 0 OR remaining < 0)", (seller,))
        assert bad[0][0] == 0, ("в лоты ушла негодная цена или количество", cmd)

    # Потолок цены держится на выставлении.
    answers, exc = await press(seller, "рынок выставить дерево 10 {}".format(cap + 1))
    assert exc is None
    assert "потолок" in " ".join(answers).lower() or "слишком" in " ".join(answers).lower(), answers

    # Лот по дикой цене, созданный в обход обработчика: казна в минус не уходит.
    oid = await db.create_market_order(seller, "wood", 10, cap * 100)
    answers, exc = await press(buyer, "рынок купить {} 10".format(oid))
    assert exc is None, exc
    assert not await troubles(buyer), await troubles(buyer)
    order = await db.get_market_order(oid)
    assert order["remaining"] == 10, ("золота не хватало — лот не должен быть продан", dict(order))

    # Дикое количество в покупке: берём не больше, чем в лоте.
    oid2 = await db.create_market_order(seller, "wood", 5, 3)
    answers, exc = await press(buyer, "рынок купить {} {}".format(oid2, HUGE))
    assert exc is None, exc
    order2 = await db.get_market_order(oid2)
    assert order2["remaining"] >= 0, dict(order2)
    assert not await troubles(buyer), await troubles(buyer)
    print("6. дикие цены и количества на рынке: потолок держится, минуса нет: OK")


# --------------------------------------------------------------------------
# F. Координаты за картой
# --------------------------------------------------------------------------
async def check_map_edges():
    from game import worldmap
    await fresh("limits_map.db")
    vk = 999940
    await mk(vk, "Координат", x=100, y=100)
    await set_levels(vk, "scout_guild", 5)
    await set_levels(vk, "kleti", 10)
    await db.set_army(vk, {"melee": 200, "carrier": 50, "cavalry": 50})
    await db.add_discovery(vk, 105, 105, 1)
    await db.add_estate(0, "vyrubka", 1, x=102, y=102,
                        expires_at=int(time.time()) + 86400)
    await mk(999941, "Сосед", x=104, y=104)

    for x, y in ((-5, -5), (0, 0), (100, 100), (199, 199), (200, 200), (201, 201),
                 (999999, 999999), (HUGE, HUGE), (10 ** 12, 1)):
        for pattern in ("карта {} {}", "атака {} {}", "владение {} {}", "владение захват {} {}",
                        "патруль {} {}", "шпионаж {} {}", "отправить отряд {} {}",
                        "встреча {} {}", "подмога {} {}", "сбор {} {}"):
            text = pattern.format(x, y)
            answers, exc = await press(vk, text)
            assert exc is None, (text, exc)
            assert answers, ("на команду никто не ответил: {}".format(text))
            for a in answers:
                assert len(a) <= 4000, (text, len(a))

    outside = await sql("SELECT COUNT(*) FROM estates WHERE x < 0 OR y < 0"
                        " OR x >= ? OR y >= ?", (worldmap.SIZE, worldmap.SIZE))
    assert outside[0][0] == 0, ("владения вне мира", outside[0][0])
    marches = await sql("SELECT x, y FROM marches WHERE vk_id = ? AND (x < 0 OR y < 0"
                        " OR x >= ? OR y >= ?)", (vk, worldmap.SIZE, worldmap.SIZE))
    assert not marches, ("походы вне мира", marches)
    assert not await troubles(vk), await troubles(vk)
    print("7. координаты за картой: ни падений, ни записей вне мира: OK")


async def main():
    check_split_unit()
    await check_long_screens()
    await check_notify_parts()
    await check_commands_routed()
    await check_wild_numbers()
    await check_market_prices()
    await check_map_edges()
    print("\nКрайние значения проверены: длина, числа, цены и координаты выдержаны.")


if __name__ == "__main__":
    asyncio.run(main())
