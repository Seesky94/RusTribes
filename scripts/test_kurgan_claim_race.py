# -*- coding: utf-8 -*-
"""Курган общий: на одну насыпь уходит один отряд — и в гонке тоже.

Отряд на курган заявляется двумя записями: войско берётся заявкой
(`db.take_army`), а сама насыпь — заявкой `db.start_expedition`. Пока войско
уже защищено, курган брался «сначала SELECT, потом INSERT»: у каждого
сообщения своё соединение, и два нажатия подряд оба успевали прочитать пусто —
на одну насыпь уходили два отряда (замер: 9 гонок из 30). Теперь проверка и
вставка идут одним `BEGIN IMMEDIATE`: второй вызов дожидается первого и видит
готовую строку.

Тест повторяет гонку много раз, потому что она ловится не всегда: под старой
проверкой дубли появлялись примерно в трети прогонов, под заявкой — ни одного.
"""
import asyncio
import os
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import db

ROUNDS = 15


async def _round(i: int) -> int:
    """Одна гонка: два одновременных отряда на одну и ту же клетку."""
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "kurgan_race_{}.db".format(i))
    await db.init_db()
    await db.create_player(980001, "Кладоискатель", "polyane")
    await db.set_coords(980001, 70, 70)
    await db.set_army(980001, {"melee": 100, "carrier": 20})
    ready = int(time.time()) + 120
    await asyncio.gather(
        db.start_expedition(980001, 1, ready, {"melee": 100, "carrier": 20}, 75, 75),
        db.start_expedition(980001, 1, ready, {"melee": 100, "carrier": 20}, 75, 75),
    )
    return len(await db.get_expeditions(980001))


async def main():
    duplicates = [i for i in range(ROUNDS) if await _round(i) != 1]
    assert not duplicates, (
        "на одну насыпь ушло два отряда в гонках: {}".format(duplicates))
    print("1. {} гонок «два отряда на одну насыпь»: ушёл всегда один: OK".format(ROUNDS))

    # Своя вторая рать на ту же насыпь не проходит и по очереди.
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "kurgan_seq.db")
    await db.init_db()
    await db.create_player(980002, "Кладоискатель2", "polyane")
    await db.set_coords(980002, 70, 70)
    ready = int(time.time()) + 120
    first = await db.start_expedition(980002, 1, ready, {"melee": 100}, 75, 75)
    second = await db.start_expedition(980002, 1, ready, {"melee": 100}, 75, 75)
    assert first is True and second is False, (first, second)
    assert len(await db.get_expeditions(980002)) == 1
    print("2. второй отряд на ту же насыпь не проходит: OK")

    # Чужой курган занят — и для другого игрока.
    await db.create_player(980003, "Чужак", "polyane")
    await db.set_coords(980003, 60, 60)
    other = await db.start_expedition(980003, 1, ready, {"melee": 100}, 75, 75)
    assert other is False, "чужая рать встала на занятую насыпь"
    # А на свободную — идёт.
    free = await db.start_expedition(980003, 1, ready, {"melee": 100}, 80, 80)
    assert free is True, "свободный курган не принял отряд"
    print("3. занятая насыпь не принимает чужую рать, свободная — принимает: OK")

    print("\nКурган общий: один отряд на насыпь — OK")


if __name__ == "__main__":
    asyncio.run(main())
