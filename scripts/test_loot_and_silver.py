# -*- coding: utf-8 -*-
"""Серебро не грабят; трофеи едут домой с обозом; статус похода понятен.

Проверяем четыре вещи, которые игрок видит в отчёте и в «Текущих делах»:
1. Серебро — не добыча: движок его не вывозит, и в отчёте его нет.
2. Рать не берёт больше, чем может увезти (по грузоподъёмности родов).
3. Трофеи не падают на склад сразу: их везёт обоз и сдают по возвращении рати.
4. Взяв город, конница гонит бегущих до ворот, а не «преследует в городе»;
   а экран «Текущие дела» прямо говорит, идёт рать в атаку или уже домой.
"""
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
from game.battle import resolve_pvp, battle_card, carry_capacity
from game.sweepers import _process_march


class Msg:
    def __init__(self, vk_id):
        self.from_id = str(vk_id)
        self.answers = []

    async def answer(self, text, **kwargs):
        self.answers.append(text)


def test_silver_is_not_loot():
    """Серебро — будущая донатная валюта: движок его не вывозит, отчёт молчит."""
    rep = resolve_pvp({"melee": 400}, {}, {"melee": 1}, 0,
                      def_resources={"gold": 1000, "silver": 500},
                      loot_share=1.0, march_kind="attack")
    assert rep["won"], rep
    assert "silver" not in (rep.get("loot") or {}), rep["loot"]
    assert rep["loot"].get("gold", 0) > 0, rep["loot"]
    # Обоз и добыча — в карточке боя: разбор говорит только о распорядке ратей.
    txt = battle_card(rep, True, "Град", "Враг", loot_pending=True)
    assert "Обоз везёт добычу" in txt, txt
    assert "Серебро" not in txt, txt
    print("1. серебро не грабится и в отчёт не попадает: OK")


def test_carry_cap_limits_loot():
    """Сколько бы ни было у врага, рать увезёт только по своей грузоподъёмности."""
    huge = {"gold": 999999, "wood": 999999, "grain": 999999,
            "stone": 999999, "iron": 999999}
    army = {"melee": 300, "carrier": 1}
    rep = resolve_pvp(dict(army), {}, {"melee": 1}, 0,
                      def_resources=dict(huge), loot_share=1.0, march_kind="attack")
    cap = carry_capacity(army)
    assert cap < sum(huge.values()), cap
    assert sum(rep["loot"].values()) == cap, (rep["loot"], cap)
    print("2. рать увозит не больше грузоподъёмности: OK")


def test_pursuit_wording():
    """Взяв город, конница гонит бегущих до ворот; в чистом поле — преследует."""
    city = resolve_pvp({"melee": 400}, {}, {"melee": 1}, 0, march_kind="attack")
    city["won"] = True
    city["pursuit"] = True
    txt = battle_card(city, True, "Град", "Враг")
    assert "до самых городских ворот" in txt, txt
    assert "продолжила преследование" not in txt, txt

    field = resolve_pvp({"melee": 400}, {}, {"melee": 1}, 0, march_kind="raid")
    field["won"] = True
    field["pursuit"] = True
    txt2 = battle_card(field, True, "Град", "Враг")
    assert "продолжила преследование" in txt2, txt2
    print("3. погоня: до ворот при взятии города, дальше — в поле: OK")


async def reset(vks):
    async with aiosqlite.connect(db.DB_PATH) as d:
        for t in ("players", "buildings", "armies", "sciences", "marches",
                  "notifications", "battle_history"):
            for vk in vks:
                await d.execute(f"DELETE FROM {t} WHERE vk_id=?", (vk,))
        await d.commit()


async def make_player(vk, name, x, y):
    await db.create_player(vk, name, "polyane")
    await db.set_coords(vk, x, y)
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("DELETE FROM armies WHERE vk_id=?", (vk,))
        await d.commit()


async def test_loot_travels_home_with_convoy():
    """Трофеи изымаются у побеждённого сразу, а нападавшему едут с обозом."""
    va, vb = 999301, 999302
    await reset([va, vb])
    await make_player(va, "Добытчик", 20, 20)
    await make_player(vb, "Казначей", 22, 22)
    await db.add_army(va, "melee", 100)
    await db.add_army(va, "carrier", 2)
    await db.add_army(vb, "melee", 1)
    await db.save_resources(vb, {"gold": 2000, "wood": 0, "grain": 0,
                                 "stone": 0, "iron": 0})
    gold_before = (await db.get_player(va))["gold"]
    await db.start_march(va, 22, 22, {"melee": 100, "carrier": 2},
                         int(time.time()) - 1, kind="rob")
    await game_main.resolve_march(await db.get_march(va))
    # Нападавший сразу ничего не получает: трофеи ещё в пути.
    assert (await db.get_player(va))["gold"] == gold_before, \
        "добыча не должна падать на склад сразу"
    # У побеждённого она уже изъята.
    assert (await db.get_player(vb))["gold"] < 2000, "у побеждённого добычу нужно изъять"
    returns = [m for m in await db.get_marches(va) if m["kind"] == "return"]
    assert returns and returns[0]["loot"], returns
    for m in await db.finish_marches_due(int(time.time()) + 10 ** 9):
        if m.get("kind") == "return":
            await _process_march(m)
    gained = (await db.get_player(va))["gold"] - gold_before
    assert gained > 0, f"по возвращении обоз должен сдать добычу, а не {gained}"
    print(f"4. трофеи едут домой с обозом и сдаются по возвращении (+{gained}): OK")


async def test_tasks_shows_march_status():
    """Экран дел прямо говорит: рать идёт в атаку или уже возвращается домой."""
    vk = 999303
    await reset([vk])
    await make_player(vk, "Гонец", 20, 20)
    await db.add_army(vk, "melee", 10)
    await db.start_march(vk, 30, 30, {"melee": 10}, int(time.time()) + 600, kind="attack")
    msg = Msg(vk)
    await game_main.send_tasks_menu(msg, dict(await db.get_player(vk)))
    text = " ".join(msg.answers)
    assert "рать идёт в атаку" in text, text

    await db.schedule_return(vk, 30, 30, {"melee": 10, "carrier": 5},
                             int(time.time()) + 300, loot={"gold": 42})
    msg2 = Msg(vk)
    await game_main.send_tasks_menu(msg2, dict(await db.get_player(vk)))
    text2 = " ".join(msg2.answers)
    assert "рать идёт домой" in text2, text2
    assert "в обозе" in text2 and "42" in text2, text2
    print("5. «Текущие дела»: идёт в атаку / возвращается с обозом: OK")


async def main():
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_loot.db")
    await db.init_db()
    await test_loot_travels_home_with_convoy()
    await test_tasks_shows_march_status()
    print("\nДОБЫЧА И СЕРЕБРО: ПРОВЕРКИ ПРОЙДЕНЫ")


if __name__ == "__main__":
    test_silver_is_not_loot()
    test_carry_cap_limits_loot()
    test_pursuit_wording()
    asyncio.run(main())
