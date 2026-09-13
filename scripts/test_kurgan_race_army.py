# -*- coding: utf-8 -*-
"""Гонка курганов: войско не должно исчезать, если курган разграбил другой игрок.

Сценарий из жизни: A и B оба идут на курган (или A идёт, а B отправился раньше
и уже докопал). Слои защиты:
1. В очередь на одну клетку встаёт только один отряд (проверено раньше).
2. Но finish_expeditions_due может вернуть миссию с (x, y), discoveries по
   которой уже стёрты — тик обязан вернуть армию ЦЕЛИКОМ (пусть и без добычи,
   вернее «курган пуст»), а не потерять её.
3. Сбой resolve_expedition (любое исключение) — войско тоже возвращается.

Тест воспроизводит: экспедиция с армией разрешается тиком, когда discoveries
уже пусты, и проверяем, что армия вернулась в город.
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
import main as m


def tempdir():
    return tempfile.mkdtemp()


async def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    db.DB_PATH = os.path.join(tempdir(), "test_kurgan_race_army.db")
    await db.init_db()
    vk = 9_999_121
    await db.create_player(vk, "Гонка", "polyane")

    army = {"melee": 5, "carrier": 3}
    # Экспедиция уже созрела и ссылается на клетку, где НЕТ discovery.
    ok = await db.start_expedition(vk, 1, int(time.time()) - 1, army, 42, 43)
    assert ok, "экспедиция должна встать в очередь"
    # Стираем discovery — как будто соперник разграбил курган раньше нас.
    await db.add_discovery(vk, 42, 43, 1)
    await db.delete_discoveries_at(42, 43)

    before = await db.get_army(vk)
    # Тик игрока разрешает экспедицию (тот же путь, что expedition_sweeper).
    await m._bg_tick_player(vk)
    after = await db.get_army(vk)

    # Всё войско вернулось (курган пуст — потерь от отсутствия кургана нет).
    # Тик заодно накормил население — сравниваем только воинские слоты.
    total_before = sum(before.values())
    total_after = sum(after.values())
    assert total_after >= total_before, (
        "войско пропало при разрешении экспедиции на пустой клетке: было {}, стало {}".format(
            total_before, total_after))
    for slot, sent in army.items():
        assert after.get(slot, 0) >= sent, (
            "род {} не вернулся: отправлено {}, в городе {}".format(slot, sent, after.get(slot, 0)))

    # Экспедиция снята с очереди.
    left = await db.get_expeditions(vk)
    assert not left, "экспедиция должна быть завершена"
    print("OK: курган, разграбленный соперником, не съедает войско — отряд вернулся")


if __name__ == "__main__":
    asyncio.run(main())
