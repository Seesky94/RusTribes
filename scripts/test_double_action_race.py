# -*- coding: utf-8 -*-
"""Два действия подряд — на одну рать и на один кошелёк.

Игрок жмёт кнопку и тут же ещё раз (или пишет команду дважды), а бот между
двумя командами успевает сделать десяток `await`. Проверяем два обещания игры:
  * войско не появляется из воздуха и не пропадает: сколько было — столько и
    осталось (в городе, в походах, в гарнизонах и в экспедициях вместе);
  * ресурсы не уходят в минус, не продаются и не покупаются дважды.

Каждый сценарий идёт двумя проходами: «подряд» (как обычно и бывает — вторая
команда видит уже изменённое состояние) и «в гонке» (`asyncio.gather`, то есть
проходы обработчиков чередуются на `await`). Второй проход — не теория:
`vkbottle` разводит каждое сообщение своей задачей, поэтому чередование
случается на живой игре.
"""
import asyncio
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import aiosqlite
import db
import main as m


class Msg:
    """Сообщение от игрока: то же, что приходит роутеру от ВК."""

    def __init__(self, vk_id, text):
        self.from_id = str(vk_id)
        self.text = text
        self.peer_id = int(vk_id)
        self.answers = []

    async def answer(self, text, **kwargs):
        self.answers.append(text)


async def _send(vk, text):
    msg = Msg(vk, text)
    await m.route_message(msg)
    return " ".join(msg.answers)


async def _fresh_db(name):
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), name)
    await db.init_db()


async def _mk(vk, name="Игрок", x=40, y=40):
    await db.create_player(vk, name, "polyane")
    await db.set_coords(vk, x, y)
    return await db.get_player(vk)


async def _set_army(vk, army):
    await db.set_army(vk, army)


async def _set_res(vk, **res):
    sets = ", ".join("{} = ?".format(k) for k in res)
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("UPDATE players SET {} WHERE vk_id = ?".format(sets),
                        (*res.values(), vk))
        await d.commit()


async def _add_building(vk, code, level):
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute(
            "INSERT OR REPLACE INTO buildings (vk_id, code, level, target_level, ready_at)"
            " VALUES (?, ?, ?, NULL, NULL)", (vk, code, level))
        await d.commit()


async def _total_army(vk):
    """Всё войско игрока: город + походы + гарнизоны + очередь найма."""
    total = dict(await db.get_army(vk))
    for slot, count in (await db.get_army_busy(vk)).items():
        total[slot] = total.get(slot, 0) + count
    for t in await db.get_trainings(vk):
        total[t["slot"]] = total.get(t["slot"], 0) + t["count"]
    return {s: c for s, c in total.items() if c}


async def _marches(vk):
    return await db.get_marches(vk)


async def _transfers(vk, kind):
    """Отправления игрока этого вида: сколько их и сколько товара в них."""
    import json
    async with aiosqlite.connect(db.DB_PATH) as d:
        cur = await d.execute(
            "SELECT res_json FROM transfers WHERE vk_from = ? AND kind = ?",
            (vk, kind))
        rows = await cur.fetchall()
    goods = {}
    for (res_json,) in rows:
        for res, n in (json.loads(res_json) or {}).items():
            goods[res] = goods.get(res, 0) + n
    return len(rows), goods


async def _run_pair(text, vk, race):
    """Два действия подряд: либо по очереди, либо вперемешку."""
    if race:
        return await asyncio.gather(_send(vk, text), _send(vk, text))
    return [await _send(vk, text), await _send(vk, text)]


# --- 1. Поход всей армией дважды -------------------------------------------
async def check_attack(race):
    await _fresh_db("race_attack.db")
    vk, target = 996001, 996002
    await _mk(vk, "Погромщик", x=40, y=40)
    await _mk(target, "Сосед", x=42, y=42)
    # Щит молодого города проверяется отдельно; здесь нужна гонка за войском.
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("UPDATE players SET created_at=datetime('now','-3 days') WHERE vk_id=?", (target,))
        await d.commit()
    await _set_army(vk, {"melee": 100, "carrier": 40})
    before = await _total_army(vk)

    answers = await _run_pair("⚔ поход всей армией 42 42", vk, race)
    after = await _total_army(vk)
    assert after == before, (
        "войско размножилось или пропало: было {}, стало {} ({})".format(before, after, answers))
    marches = await _marches(vk)
    assert len(marches) == 1, ("поход ушёл дважды", [(x["kind"], x["army"]) for x in marches])
    return answers


# --- 2. Найм дважды (хватает ровно на один заказ) --------------------------
async def check_hire(race):
    await _fresh_db("race_hire.db")
    vk = 996011
    await _mk(vk, "Наниматель", x=50, y=50)
    await _set_army(vk, {"melee": 0, "carrier": 0})
    # Казарма нужна для найма, а денег кладём ровно на один заказ из ста.
    # Клети — под самый верх: казна выше амбаров не живёт, и ленивый тик
    # срезал бы кошель по потолку города (5000 у новичка), а вместе с ним —
    # и сам заказ. Это ловушка самой проверки, а не двойное списание.
    await _add_building(vk, "dvor_druzhiny", 1)
    await _add_building(vk, "kleti", 10)
    from game.units import UNIT_BY_CODE
    cost = UNIT_BY_CODE["melee"].cost
    purse = {k: int(v * 100 * 1.02) + 1 for k, v in cost.items()}
    purse["grain"] = max(1000, purse.get("grain", 0))
    await _set_res(vk, **purse)
    before = await _total_army(vk)
    was = await db.get_player(vk)
    if os.environ.get("RACE_DEBUG"):
        print("   [debug hire] db={} gold={} cost={} purse={}".format(
            db.DB_PATH, was["gold"], cost, purse))

    answers = await _run_pair("нанять пехота 100", vk, race)
    army = await db.get_army(vk)
    now = await db.get_player(vk)
    queued = await db.get_trainings(vk)
    assert now["gold"] >= 0 and now["wood"] >= 0, ("ресурсы ушли в минус", dict(now))
    hired = army.get("melee", 0) + sum(t["count"] for t in queued if t["slot"] == "melee")
    assert hired == 100, ("нанято больше, чем оплачено", hired, answers)
    after = await _total_army(vk)
    assert sum(after.values()) == sum(before.values()) + 100, (before, after, answers)
    spent = was["gold"] - now["gold"]
    assert spent <= was["gold"], (spent, dict(now))
    return answers


# --- 3. Продажа ресурсов дважды -------------------------------------------
async def check_sell(race):
    await _fresh_db("race_sell.db")
    vk = 996021
    await _mk(vk, "Торговец", x=60, y=60)
    await _set_res(vk, gold=100, wood=1000)

    answers = await _run_pair("продать дерево 600", vk, race)
    now = await db.get_player(vk)
    assert now["wood"] >= 0, ("дерево ушло в минус", dict(now))
    sold = 1000 - now["wood"]
    assert sold <= 1000, ("продано больше, чем было", sold, answers)
    assert now["gold"] <= 100 + 600 * 10, (dict(now), answers)
    return answers, sold


# --- 4. Отряд на курган дважды --------------------------------------------
async def check_expedition(race):
    await _fresh_db("race_expedition.db")
    vk = 996031
    await _mk(vk, "Кладоискатель", x=70, y=70)
    await _set_army(vk, {"melee": 100, "carrier": 20})
    await db.add_discovery(vk, 75, 75, 1)
    before = await _total_army(vk)
    disc = (await db.get_discoveries(vk))[0]

    answers = await _run_pair("отправить отряд 75 75", vk, race)
    after = await _total_army(vk)
    assert after == before, (
        "войско размножилось или пропало: было {}, стало {} ({})".format(before, after, answers))
    exps = await db.get_expeditions(vk)
    assert len(exps) == 1, ("на курган ушли два отряда", [e["army"] for e in exps])
    return answers


# --- 5. Роспуск войска дважды ---------------------------------------------
async def check_dismiss(race):
    await _fresh_db("race_dismiss.db")
    vk = 996041
    await _mk(vk, "Ратоборец", x=80, y=80)
    await _set_army(vk, {"melee": 150})

    answers = await _run_pair("распустить пехота 100", vk, race)
    left = (await db.get_army(vk)).get("melee", 0)
    assert left >= 0, ("войско ушло в минус", left, answers)
    assert left >= 50, ("распустили больше, чем есть", left, answers)
    assert left <= 150, ("распущено дважды", left, answers)
    return answers, left


# --- 6. Набег на лагерь ватаги дважды -------------------------------------
async def check_camp(race):
    await _fresh_db("race_camp.db")
    vk = 996051
    await _mk(vk, "Разоритель", x=90, y=90)
    await _set_army(vk, {"melee": 80, "carrier": 10})
    await db.spawn_camp(92, 92, 300)
    before = await _total_army(vk)

    answers = await _run_pair("разорить лагерь 92 92", vk, race)
    after = await _total_army(vk)
    assert after == before, (
        "войско размножилось или пропало: было {}, стало {} ({})".format(before, after, answers))
    raids = [x for x in await _marches(vk) if x["kind"] == "camp_destroy"]
    assert len(raids) == 1, ("на лагерь ушли две рати", len(raids), answers)
    return answers


# --- 7. Захват владения дважды --------------------------------------------
async def check_estate(race):
    await _fresh_db("race_estate.db")
    vk = 996061
    await _mk(vk, "Помещик", x=100, y=100)
    await _set_army(vk, {"melee": 60, "carrier": 15})
    await db.add_estate(0, "vyrubka", 1, x=102, y=102)
    before = await _total_army(vk)

    answers = await _run_pair("владение захват 102 102 пехота 40 обозники 10", vk, race)
    after = await _total_army(vk)
    assert after == before, (
        "войско размножилось или пропало: было {}, стало {} ({})".format(before, after, answers))
    claims = [x for x in await _marches(vk) if x["kind"] == "estate_capture"]
    # У захвата владения своё правило: если просимых воинов дома меньше, чем
    # просили, уходит остаток (так игрок не остаётся с отказом при городском
    # войске). Поэтому вторая команда даёт второй поход — но только из того,
    # что осталось дома: в сумме походы не больше той рати, что была в городе.
    pooled = {}
    for c in claims:
        for slot, n in (c["army"] or {}).items():
            assert n > 0, ("в отряде ноль или минус воинов", c["army"], answers)
            pooled[slot] = pooled.get(slot, 0) + n
    for slot, n in pooled.items():
        assert n <= before.get(slot, 0), (
            "уведено больше, чем было: {} {} из {}".format(slot, n, before.get(slot, 0)), answers)
    return answers, len(claims), pooled


# --- 8. «Встреча» дважды --------------------------------------------------
async def check_meet(race):
    await _fresh_db("race_meet.db")
    vk, foe = 996071, 996072
    await _mk(vk, "Оборонец", x=40, y=40)
    await _mk(foe, "Налётчик", x=43, y=43)
    # Дозор Гильдии разведчиков: без него чужой рати не видно и «встречи» нет.
    await _add_building(vk, "scout_guild", 1)
    await _set_army(vk, {"melee": 70, "carrier": 10})
    import time as _t
    await db.start_march(foe, 40, 40, {"melee": 50}, int(_t.time()) + 3600,
                         kind="attack")
    before = await _total_army(vk)

    answers = await _run_pair("встреча", vk, race)
    after = await _total_army(vk)
    assert after == before, (
        "войско размножилось или пропало: было {}, стало {} ({})".format(before, after, answers))
    meets = [x for x in await _marches(vk) if x["kind"] == "meet"]
    assert len(meets) == 1, ("навстречу вышли две рати", len(meets), answers)
    return answers


# --- 9. Покупка лота дважды ------------------------------------------------
async def check_market_buy(race):
    await _fresh_db("race_market.db")
    seller, buyer = 996081, 996082
    await _mk(seller, "Купец", x=30, y=30)
    await _mk(buyer, "Покупатель", x=32, y=32)
    await _set_res(seller, wood=4000)
    # Кошель — ниже потолка амбаров: тик срезает излишек, и в разнице
    # «до/после» оказался бы не расход, а потолок города.
    await _add_building(buyer, "kleti", 10)
    await _set_res(buyer, gold=50000)
    await _set_army(buyer, {"carrier": 5, "melee": 40})
    order_id = await db.create_market_order(seller, "wood", 10, 3)
    assert order_id and order_id > 0, order_id
    gold_before = (await db.get_player(buyer))["gold"]

    answers = await _run_pair("рынок купить {} 10".format(order_id), buyer, race)
    order = await db.get_market_order(order_id)
    now = await db.get_player(buyer)
    army = await db.get_army(buyer)
    assert order["remaining"] >= 0, ("лот продан дважды", dict(order), answers)
    assert 10 - order["remaining"] <= 10, (dict(order), answers)
    assert army.get("carrier", 0) >= 0 and army.get("melee", 0) >= 0, (
        "обоз или охрана ушли в минус", army, answers)
    assert army.get("carrier", 0) <= 5 and army.get("melee", 0) <= 40, (
        "войско выросло из воздуха", army, answers)
    arrivals, goods = await _transfers(buyer, "market")
    assert arrivals == 1, ("за товаром ушли два обоза", arrivals, answers)
    assert goods.get("wood", 0) == 10, ("товара уехало больше, чем в лоте", goods, answers)
    spent = gold_before - now["gold"]
    if os.environ.get("RACE_DEBUG"):
        print("   [debug market] db={} gold {} → {} остаток {}".format(
            db.DB_PATH, gold_before, now["gold"], order["remaining"]))
    assert spent <= 3 * 10, ("золото списано дважды", spent, gold_before, dict(now), answers)
    return answers, dict(order)


# --- 10. Улучшение здания дважды (одни и те же ресурсы) --------------------
async def check_upgrade(race):
    await _fresh_db("race_upgrade.db")
    vk = 996091
    await _mk(vk, "Зодчий", x=110, y=110)
    from game.buildings import BUILDING_BY_CODE, cost_for
    b = BUILDING_BY_CODE["dvor_drovoseka"]
    costs = cost_for(b, 1)
    await _set_res(vk, **costs)

    answers = await _run_pair("🏗 улучшить {}".format(b.title), vk, race)
    now = await db.get_player(vk)
    for res in costs:
        assert now[res] >= 0, ("ресурсы ушли в минус", res, now[res], answers)
    levels = await db.get_levels(vk)
    target = levels.get(b.code, {}).get("target_level")
    assert target == 1, ("стройка не одна или не та", target, answers)
    spent = sum(costs.values()) - sum(now[r] for r in costs)
    assert spent == sum(costs.values()), (
        "списано не ровно один раз", spent, sum(costs.values()), answers)
    return answers, spent


async def main():
    print("== действия подряд (как в жизни) ==")
    await check_attack(race=False)
    print("1. поход всей армией дважды: ушёл один, войско то же: OK")
    await check_hire(race=False)
    print("2. найм дважды: оплачен один, войско ровно на сто больше: OK")
    _, sold = await check_sell(race=False)
    print("3. продажа дважды: продано {} дерева из 1000, минуса нет: OK".format(sold))
    await check_expedition(race=False)
    print("4. отряд на курган дважды: ушёл один, войско то же: OK")
    _, left = await check_dismiss(race=False)
    print("5. роспуск дважды: осталось {} из 150, минуса нет: OK".format(left))
    await check_camp(race=False)
    print("6. набег на лагерь дважды: ушла одна рать, войско то же: OK")
    _, n_claims, pooled = await check_estate(race=False)
    print("7. захват владения дважды: походов {}, войско то же, ушло {}: OK".format(
        n_claims, pooled))
    await check_meet(race=False)
    print("8. «встреча» дважды: вышла одна рать, войско то же: OK")
    _, order = await check_market_buy(race=False)
    print("9. покупка лота дважды: лот продан один раз (остаток {}), обоз один: OK".format(
        order["remaining"]))
    _, spent = await check_upgrade(race=False)
    print("10. улучшение дважды: списано {} ровно один раз: OK".format(spent))

    print("\n== те же два действия в гонке (обработчики чередуются) ==")
    await check_attack(race=True)
    print("1. поход всей армией дважды в гонке: ушёл один: OK")
    await check_hire(race=True)
    print("2. найм дважды в гонке: оплачен один: OK")
    _, sold = await check_sell(race=True)
    print("3. продажа дважды в гонке: продано {} из 1000: OK".format(sold))
    await check_expedition(race=True)
    print("4. отряд на курган дважды в гонке: ушёл один: OK")
    _, left = await check_dismiss(race=True)
    print("5. роспуск дважды в гонке: осталось {} из 150: OK".format(left))
    await check_camp(race=True)
    print("6. набег на лагерь дважды в гонке: ушла одна рать: OK")
    _, n_claims, pooled = await check_estate(race=True)
    print("7. захват владения дважды в гонке: походов {}, войско то же, ушло {}: OK".format(
        n_claims, pooled))
    await check_meet(race=True)
    print("8. «встреча» дважды в гонке: вышла одна рать: OK")
    _, order = await check_market_buy(race=True)
    print("9. покупка лота дважды в гонке: остаток {}, обоз один: OK".format(
        order["remaining"]))
    _, spent = await check_upgrade(race=True)
    print("10. улучшение дважды в гонке: списано {} один раз: OK".format(spent))

    print("\nДвойных действий нет: ни лишнего войска, ни лишних трат.")


if __name__ == "__main__":
    asyncio.run(main())
