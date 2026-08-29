'''Поведенческий тест многоочередного найма (наука «Войсковая выучка»).'''
import asyncio
import os
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.chdir(Path(__file__).resolve().parents[1])

import db as db
import game.units as units
from main import training_queue_limit, try_hire
from main import BUILDING_BY_CODE, cost_for

_MSG = type("M", (), {})


async def build(code: str, vk: int):
    b = BUILDING_BY_CODE[code]
    if not await db.spend_resources(vk, cost_for(b, 1)):
        raise RuntimeError("не хватило на постройку " + code)
    await db.start_construction(vk, b.code, 1, int(time.time()) - 1)
    await db.finish_constructions(vk, int(time.time()))


def make_msg():
    class M:
        sent = []

        async def answer(self, text, keyboard=None):
            self.sent.append(text)
    return M()


async def main():
    tmp = tempfile.mkdtemp()
    db.DB_PATH = os.path.join(tmp, "test.db")
    await db.init_db()
    vk = 38011
    await db.create_player(vk, "Тест", "polyane")
    p = await db.get_player(vk)
    for code in ("dvor_druzhiny", "strelkovy_dvor", "konushnya", "izby"):
        await build(code, vk)

    order = 0

    async def hire(unit_code, count):
        nonlocal order
        order += 1
        u = units.UNIT_BY_CODE[unit_code]
        m = make_msg()
        await try_hire(m, p, u, count)
        txt = m.sent[-1] if m.sent else "(нет ответа)"
        return txt

    # Без науки — 1 очередь.
    assert await training_queue_limit(vk) == 1
    t1 = await hire("melee", 2)
    assert "Найм начат" in t1, t1
    t2 = await hire("ranged", 2)
    assert "очереди найма заняты" in t2, t2
    assert (await db.count_active_trainings(vk)) == 1

    # Наука I (уровень 1) открывает 2-ю очередь.
    await db.learn_science(vk, "voysko1")
    assert await training_queue_limit(vk) == 2
    await db.spend_resources(vk, {"gold": 1000, "wood": 1000, "grain": 1000})
    t3 = await hire("ranged", 2)
    assert "Найм начат" in t3, t3
    assert (await db.count_active_trainings(vk)) == 2

    # Науки I–V (уровень 5) — 6 очередей.
    for c in ("voysko2", "voysko3", "voysko4", "voysko5"):
        await db.learn_science(vk, c)
    assert await training_queue_limit(vk) == 6

    await db.spend_resources(vk, {"gold": 5000, "wood": 5000, "grain": 5000})
    for code in ("melee", "ranged", "cavalry", "carrier"):
        m = make_msg()
        await try_hire(m, p, units.UNIT_BY_CODE[code], 1)
        assert "Найм начат" in m.sent[-1], m.sent[-1]
    assert (await db.count_active_trainings(vk)) == 6

    print("Многоочередный найм: 1 → 2 → 6 очередей: OK")


asyncio.run(main())
print("ТЕСТ МНОГООЧЕРЕДНОГО НАЙМА ПРОЙДЕН")