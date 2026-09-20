# -*- coding: utf-8 -*-
"""Прощупывание краёв: чего игра не должна бояться.

Четыре оси, по которым крайние значения кусаются чаще всего:

  A. Длина ответа. У ВК сообщение длиной больше 4096 знаков не уходит вовсе
     (ошибка API), а «answer» ничем не режется — в отличие от уведомлений,
     где есть обрез на 4000. Значит, чем больше у игрока дел и владений, тем
     ближе какой-нибудь экран к молчанию. Мерим каждый ответ живьём.
  B. Огромные и отрицательные числа в командах: найм, роспуск, продажа, дань,
     выбор состава, окно сбора. Обещание одно — числа не выше того, что есть,
     казна не в минусе, войско не из воздуха.
  C. Дикие цены на рынке: потолок цены, ноль, отрицательная, миллиард,
     покупка на больше, чем в лоте.
  D. Координаты за картой: мир 200×200, а написать можно что угодно — вместе
     с минусами и двенадцатью знаками. Ни одна команда не должна ни падать,
     ни портить дело игрока.

Запуск:  python scripts/probe_limits.py
Отчёт печатает находки, а не «всё хорошо».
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

# У ВК поток сообщения — 4096 знаков; уведомления у нас режутся на 4000,
# а прямые ответы — нет. Запас в десять знаков оставляем на служебный хвост.
VK_LIMIT = 4096
WARN_LIMIT = 4000

FINDINGS = []


def note(kind, text):
    FINDINGS.append((kind, text))
    print("  [{:8}] {}".format(kind, text))


class Msg:
    def __init__(self, vk_id, text):
        self.from_id = str(vk_id)
        self.text = text
        self.peer_id = int(vk_id)
        self.answers = []

    async def answer(self, text, **kwargs):
        self.answers.append(text or "")


async def press(vk, text):
    """Живой проход команды через бота: (ответы, исключение или None).

    Идём через `dispatcher` — это тот же путь, что у сообщения из ВК, вместе с
    обёрткой, которая режет длинный ответ на части.
    """
    msg = Msg(vk, text)
    try:
        await M.dispatcher(msg)
    except Exception as exc:  # крах — это находка, а не повод остановиться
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


# Денежные и счётные поля игрока. Список берём из самой базы: схема растёт,
# а проверять «нет ли где минуса» хочется всегда и по всем полям сразу.
NUMERIC = ("gold", "wood", "grain", "stone", "iron", "silver", "silver_earned",
           "science_points", "population_debt")


async def troubles(vk):
    """Всё, что у игрока не должно быть: минусы и отрицательные счётчики."""
    row = dict(await db.get_player(vk))
    bad = []
    for field in NUMERIC:
        if field in row and row[field] is not None and float(row[field]) < 0:
            bad.append("{}={}".format(field, row[field]))
    for (slot, count) in await sql("SELECT slot, count FROM armies WHERE vk_id = ?", (vk,)):
        if count < 0:
            bad.append("войско {}={}".format(slot, count))
    for (code, level) in await sql("SELECT code, level FROM buildings WHERE vk_id = ?", (vk,)):
        if level is not None and level < 0:
            bad.append("здание {} ур. {}".format(code, level))
    left = await sql("SELECT COUNT(*) FROM market_orders WHERE seller_vk_id = ?"
                     " AND (remaining < 0 OR amount < 0 OR price < 0)", (vk,))
    if left[0][0]:
        bad.append("лотов с минусом: {}".format(left[0][0]))
    return bad


async def snapshot(vk):
    """Снимок строки игрока: чем отказ мог сдвинуть казну."""
    return dict(await db.get_player(vk))


def field_diff(before, after):
    out = []
    for k, v in before.items():
        a = after.get(k)
        if isinstance(v, int) and isinstance(a, int) and v != a:
            out.append("{}: {} → {}".format(k, v, a))
    return out


async def army_total(vk):
    total = 0
    for (count,) in await sql("SELECT count FROM armies WHERE vk_id = ?", (vk,)):
        total += max(0, count)
    for (n,) in await sql("SELECT COUNT(*) FROM marches WHERE vk_id = ?", (vk,)):
        pass
    return total


# --------------------------------------------------------------------------
# A. Длина ответов у лимита ВК
# --------------------------------------------------------------------------
FAT = 999900
LOTS = [999901, 999902]


async def seed_fat():
    """Игрок «на пике»: полная застройка, все науки, куча владений и дел."""
    await fresh("probe_fat.db")
    await mk(FAT, "Толстый", x=100, y=100)
    await set_levels(FAT, "scout_guild", 10)
    # Клети — на максимум: амбары держат 90 000 (108 000 с «Житницей»), и тик
    # срезает всё, что выше: казна выше амбаров не живёт. Это не баг пробы,
    # а правило игры, поэтому крупные суммы держим ниже потолка.
    await set_levels(FAT, "kleti", 10)
    await sql("UPDATE players SET gold=80000, wood=80000, grain=80000,"
              " stone=80000, iron=80000, silver=80000"
              " WHERE vk_id=?", (FAT,))
    # Полная застройка: все здания и гильдии на максимуме.
    from game.buildings import BUILDINGS
    for b in BUILDINGS:
        await set_levels(FAT, b.code, b.max_level)
    # Все науки.
    from game.sciences import SCIENCES
    for s in SCIENCES:
        await db.learn_science(FAT, s.code)
    # Куча владений — по разным типам и клеткам. Бертём с запасом: у живого
    # топ-игрока их 44, а список владений — самый длинный ответ в игре.
    from game.estates import ESTATE_TYPES
    for i in range(60):
        et = ESTATE_TYPES[i % len(ESTATE_TYPES)]
        await db.add_estate(FAT, et.code, 1 + i % 3,
                            x=20 + i, y=20, expires_at=int(time.time()) + 86400 * 20)
    # Курганы, витязи, артефакты, знамёна.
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
    # Войско: всех родов помногу, и часть в походах.
    from game.units import UNIT_BY_CODE
    await db.set_army(FAT, {code: 1000 for code in UNIT_BY_CODE})
    kinds = ("attack", "rob", "slaves", "reinforce", "camp_destroy", "return")
    for i in range(12):
        await db.start_march(FAT, 40 + i, 41, {"melee": 100, "carrier": 50},
                             int(time.time()) + 3600 + i, kind=kinds[i % len(kinds)])
    # Гарнизоны в чужих владениях.
    for i in range(6):
        await db.add_garrison(FAT, 20 + i, 20, {"melee": 20})
    # Вести: много и подлиннее.
    for i in range(40):
        await db.add_notification(FAT, "📜 Весть {}. {}".format(i, "слово " * 20))
    # Братчина с полным столом.
    clan_id = await db.create_clan(FAT, "Толстая братчина")
    for i in range(20):
        vk = 999910 + i
        await mk(vk, "Соратник {}".format(i), x=110 + i, y=110)
        await db.join_clan(vk, clan_id)
    # Рынок: чужие лоты, чтобы было что покупать.
    for i, vk in enumerate(LOTS):
        await mk(vk, "Купец {}".format(i), x=150, y=150)
        await sql("UPDATE players SET wood=999999 WHERE vk_id=?", (vk,))
        await db.create_market_order(vk, "wood", 500, 3)
    return clan_id


def screen_commands():
    """Всё, что игрок может нажать и написать: кнопки и команды верхнего уровня."""
    from screens.commands import TOP_LEVEL_COMMANDS, MENU_ALIASES
    out = []
    for cmd in list(TOP_LEVEL_COMMANDS) + list(MENU_ALIASES):
        if cmd and cmd not in out:
            out.append(cmd)
    return out


async def probe_lengths():
    print("\nA. Длина ответов (лимит ВК {} знаков)".format(VK_LIMIT))
    await seed_fat()
    worst = []
    split = 0
    for cmd in screen_commands():
        answers, exc = await press(FAT, cmd)
        if exc is not None:
            note("КРАХ", "{} → {}".format(cmd, exc))
            continue
        if not answers:
            note("МОЛЧИТ", "{} — экран не ответил вовсе".format(cmd))
            continue
        for a in answers:
            if "Не понял команду" in a:
                note("НЕ ЗНАЕТ", "{} — команда вообще не разобрана".format(cmd))
        sizes = [len(a) for a in answers]
        for a in answers:
            if len(a) > VK_LIMIT:
                note("ДЛИНА", "{}: ответ {} знаков — ВК такой не отправит".format(cmd, len(a)))
            elif len(a) > WARN_LIMIT:
                note("ДЛИНА", "{}: ответ {} знаков — впритык к лимиту".format(cmd, len(a)))
        if len(answers) > 1:
            split += 1
        worst.append((max(sizes), sum(sizes), len(answers), cmd))
    worst.sort(reverse=True)
    print("  Самые длинные ответы:")
    for one, total, parts, cmd in worst[:10]:
        print("    {:5} / {:5} в {} частях — {}".format(one, total, parts, cmd))
    print("  Ответов, ушедших несколькими сообщениями: {}".format(split))


# --------------------------------------------------------------------------
# B. Огромные и отрицательные числа
# --------------------------------------------------------------------------
EDGE = 999920
EDGE2 = 999921
HUGE = 10 ** 18


async def probe_numbers():
    print("\nB. Огромные и отрицательные числа в командах")
    await fresh("probe_numbers.db")
    await mk(EDGE, "Счётчик", x=60, y=60)
    await mk(EDGE2, "Сосед", x=62, y=62)
    await set_levels(EDGE, "dvor_druzhiny", 5)
    await set_levels(EDGE, "scout_guild", 5)
    await set_levels(EDGE, "kleti", 10)
    await sql("UPDATE players SET gold=50000, wood=50000, grain=50000, stone=50000,"
              " iron=50000, silver=50 WHERE vk_id=?", (EDGE,))
    await db.set_army(EDGE, {"melee": 500, "carrier": 100, "cavalry": 100})
    await db.add_estate(0, "vyrubka", 1, x=64, y=64, expires_at=int(time.time()) + 86400 * 30)
    await db.add_discovery(EDGE, 66, 66, 1)

    commands = [
        "нанять пехота {}".format(HUGE),
        "нанять пехота -5",
        "нанять пехота 999999999",
        "нанять пехота 0",
        "распустить пехота {}".format(HUGE),
        "распустить пехота -5",
        "распустить все пехота",
        "распустить обозники 999999999",
        "продать {} дерево".format(HUGE),
        "продать -5 дерево",
        "дань 62 62 дерево {}".format(HUGE),
        "дань 62 62 дерево -5",
        "рынок выставить дерево {} 1".format(HUGE),
        "рынок выставить дерево 10 {}".format(HUGE),
        "рынок купить 1 {}".format(HUGE),
        "владение захват 64 64 пехота {}".format(HUGE),
        "отправить отряд 66 66 пехота {}".format(HUGE),
        "поход всей армией 62 62",
        "сбор 62 62 {}".format(HUGE),
        "караван разграбить",
        "атаковать архикурган",
    ]
    for cmd in commands:
        before = await troubles(EDGE)
        before_army = await army_total(EDGE)
        was = await snapshot(EDGE)
        answers, exc = await press(EDGE, cmd)
        after = await troubles(EDGE)
        after_army = await army_total(EDGE)
        moved = field_diff(was, await snapshot(EDGE))
        if moved and "не хватает" in " ".join(answers).lower():
            note("ДВИЖЕНИЕ", "отказ по деньгам всё равно сдвинул казну: {}".format(moved))
        if exc is not None:
            note("КРАХ", "{} → {}".format(cmd, exc))
            continue
        if not answers:
            note("МОЛЧИТ", "{} — ни одного ответа".format(cmd))
        if after:
            note("МИНУС", "{} → {}".format(cmd, "; ".join(after)))
        if after_army > before_army + 10 ** 4:
            note("РОСТ", "{}: войско {} → {}".format(cmd, before_army, after_army))
        longest = max((len(a) for a in answers), default=0)
        if longest > WARN_LIMIT:
            note("ДЛИНА", "{}: ответ {} знаков".format(cmd, longest))


# --------------------------------------------------------------------------
# C. Дикие цены на рынке
# --------------------------------------------------------------------------
async def probe_market():
    print("\nC. Дикие цены на рынке")
    await fresh("probe_market.db")
    seller, buyer = 999930, 999931
    await mk(seller, "Продавец", x=70, y=70)
    await mk(buyer, "Покупатель", x=72, y=72)
    # Клети — на максимум (амбары 90 000): тик срезает всё, что выше потолка,
    # и крупные суммы держим ниже, чтобы числа значили то, что намерили.
    await set_levels(seller, "kleti", 10)
    await set_levels(buyer, "kleti", 10)
    await sql("UPDATE players SET wood=80000, gold=80000, iron=80000 WHERE vk_id=?", (seller,))
    await sql("UPDATE players SET wood=0, gold=80000 WHERE vk_id=?", (buyer,))

    # Что говорит сам обработчик на дикие цены.
    for cmd in ("рынок выставить дерево 100 0",
                "рынок выставить дерево 100 -5",
                "рынок выставить дерево 100 {}".format(HUGE),
                "рынок выставить дерево 0 5",
                "рынок выставить дерево -100 5"):
        answers, exc = await press(seller, cmd)
        if exc is not None:
            note("КРАХ", "{} → {}".format(cmd, exc))
        elif not answers:
            note("МОЛЧИТ", cmd)
        # Лот не должен появиться с отрицательной ценой/количеством.
        bad = await sql("SELECT COUNT(*) FROM market_orders WHERE seller_vk_id=?"
                        " AND (price <= 0 OR amount <= 0 OR remaining < 0)", (seller,))
        if bad[0][0]:
            note("ЦЕНА", "{} → в лот ушла негодная цена/количество".format(cmd))

    # Потолок цены на самом деле держится?
    from game.market import market_max_price
    print("  потолок цены за дерево: {}".format(market_max_price("wood")))

    # Дикий лот, созданный в обход обработчика: покупатель не должен уйти в минус.
    await db.create_market_order(seller, "wood", 10, market_max_price("wood") * 100)
    rows = await sql("SELECT id, price FROM market_orders WHERE seller_vk_id=?", (seller,))
    order_id, price = rows[-1]
    was = await snapshot(buyer)
    answers, exc = await press(buyer, "рынок купить {} 10".format(order_id))
    now = await snapshot(buyer)
    if exc is not None:
        note("КРАХ", "покупка дикого лота → {}".format(exc))
    bad = await troubles(buyer)
    if bad:
        note("МИНУС", "покупка лота по цене {} → {}".format(price, "; ".join(bad)))
    moved = field_diff(was, now)
    print("  лот по {} за штуку (10 штук = {}), казна {}: изменения {}".format(
        price, price * 10, was["gold"], moved or "нет"))
    print("    ответ бота: {}".format(" | ".join(a[:120] for a in answers)))
    if "недоступен" in " ".join(answers) and moved:
        note("ДВИЖЕНИЕ", "отказ по лоту всё равно сдвинул казну: {}".format(moved))

    # Покупка сильно больше, чем в лоте.
    await db.create_market_order(seller, "wood", 5, 3)
    rows = await sql("SELECT id FROM market_orders WHERE seller_vk_id=? ORDER BY id DESC", (seller,))
    answers, exc = await press(buyer, "рынок купить {} {}".format(rows[0][0], HUGE))
    if exc is not None:
        note("КРАХ", "покупка всего лота диким числом → {}".format(exc))
    left = await sql("SELECT remaining FROM market_orders WHERE id=?", (rows[0][0],))
    if left and left[0][0] < 0:
        note("МИНУС", "остаток лота ушёл в минус: {}".format(left[0][0]))
    bad = await troubles(buyer)
    if bad:
        note("МИНУС", "дикая покупка → {}".format("; ".join(bad)))


# --------------------------------------------------------------------------
# D. Координаты за картой
# --------------------------------------------------------------------------
async def probe_coords():
    print("\nD. Координаты за картой (мир {}×{})".format(
        __import__("game.worldmap", fromlist=["SIZE"]).SIZE,
        __import__("game.worldmap", fromlist=["SIZE"]).SIZE))
    await fresh("probe_coords.db")
    vk = 999940
    await mk(vk, "Координат", x=100, y=100)
    await set_levels(vk, "scout_guild", 5)
    await set_levels(vk, "kleti", 10)
    await db.set_army(vk, {"melee": 200, "carrier": 50, "cavalry": 50})
    await db.add_discovery(vk, 105, 105, 1)
    await db.add_estate(0, "vyrubka", 1, x=102, y=102, expires_at=int(time.time()) + 86400)
    await mk(999941, "Сосед", x=104, y=104)

    pairs = [(-5, -5), (0, 0), (100, 100), (199, 199), (200, 200),
             (201, 201), (999999, 999999), (HUGE, HUGE), (10 ** 12, 1)]
    for x, y in pairs:
        for cmd in ("карта {} {}", "атака {} {}", "владение {} {}", "владение захват {} {}",
                    "патруль {} {}", "шпионаж {} {}", "отправить отряд {} {}", "встреча {} {}"):
            text = cmd.format(x, y)
            answers, exc = await press(vk, text)
            if exc is not None:
                note("КРАХ", "{} → {}".format(text, exc))
            elif not answers:
                note("МОЛЧИТ", text)

    # Владение «за краем» не должно занимать клетки вне мира.
    outside = await sql("SELECT COUNT(*) FROM estates WHERE x < 0 OR y < 0"
                        " OR x >= 200 OR y >= 200")
    if outside[0][0]:
        note("КАРТА", "владельцев/дач вне мира: {}".format(outside[0][0]))
    marches = await sql("SELECT x, y FROM marches WHERE vk_id=? AND (x < 0 OR y < 0"
                        " OR x >= 200 OR y >= 200)", (vk,))
    if marches:
        note("КАРТА", "походы вне мира: {}".format(marches[:5]))
    frame = (await db.get_player(vk))["menu"] or ""
    if frame:
        for part in frame.replace(":", " ").split():
            pass
    bad = await troubles(vk)
    if bad:
        note("МИНУС", "после координатных команд → {}".format("; ".join(bad)))


async def probe_notify():
    """Длина уведомления — тот же лимит, но дорога другая (не answer, а API)."""
    print("\nE. Уведомления в «Вести» и в чат")
    from game import messaging

    class FakeApi:
        def __init__(self):
            self.sent = []

        async def send(self, **kwargs):
            self.sent.append(kwargs)

    class FakeBot:
        def __init__(self):
            self.api = type("Api", (), {"messages": FakeApi()})()

    real_bot = messaging.bot
    fake = FakeBot()
    messaging.bot = fake
    try:
        long_text = "\n".join("📜 строка вести номер {} — {}".format(i, "слово " * 8)
                             for i in range(200))
        await messaging.notify(999950, long_text, kind="probe_length")
        sent = fake.api.messages.sent
        if not sent:
            note("МОЛЧИТ", "уведомление не ушло вовсе")
        for one in sent:
            if len(one["message"]) > VK_LIMIT:
                note("ДЛИНА", "уведомление в {} знаков — ВК такого не примет".format(
                    len(one["message"])))
        stored = await db.get_notifications(999950, limit=5)
        if stored and len(stored[0]["text"]) < len(long_text):
            note("ОБРЕЗ", "в «Вести» легло {} знаков из {}".format(
                len(stored[0]["text"]), len(long_text)))
        print("  уведомление в {} знаков ушло {} частями, в «Вести» — целиком".format(
            len(long_text), len(sent)))
    finally:
        messaging.bot = real_bot


class _Tee:
    """Печать разом на экран и в отчёт: промер остаётся в logs/."""

    def __init__(self, *streams):
        self.streams = streams

    def write(self, text):
        for one in self.streams:
            one.write(text)

    def flush(self):
        for one in self.streams:
            one.flush()


async def main():
    import contextlib
    import io

    buf = io.StringIO()
    with contextlib.redirect_stdout(_Tee(sys.stdout, buf)):
        print("=== Прощупывание краёв ===")
        await probe_lengths()
        await probe_numbers()
        await probe_market()
        await probe_coords()
        await probe_notify()
        print("\n=== Итог: находок {} ===".format(len(FINDINGS)))
        for kind, text in FINDINGS:
            print("  [{:8}] {}".format(kind, text))
    out = Path("logs/probe_limits.txt")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(buf.getvalue(), encoding="utf-8")
    print("Отчёт записан: {}".format(out))


if __name__ == "__main__":
    asyncio.run(main())
