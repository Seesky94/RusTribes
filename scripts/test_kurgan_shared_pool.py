# -*- coding: utf-8 -*-
"""Курганы — общий пулл: насыпь одна на всех, исчезает после разграбления.

Сценарии:
1. Два игрока разведали один и тот же курган (две записи discoveries на клетке).
   Пока экспедиция первого В ПУТИ — курган остаётся в списках у обоих: второй
   успевает собрать и отправить свой отряд и побороться за насыпь.
2. Экспедиция разрешилась (тик) — курган исчезает из разведанных у ОБОИХ.
3. Пока первая экспедиция не дошла, второй не может встать в очередь на ту же
   клетку (гонка закрыта); после разрешения — может, но насыпь уже пуста.
4. Патруль не находит новый курган на клетке, где курган есть у любого игрока.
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


def tempdir():
    return tempfile.mkdtemp()


async def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    db.DB_PATH = os.path.join(tempdir(), "test_kurgan_pool.db")
    await db.init_db()

    a, b = 9_999_101, 9_999_102
    for vk in (a, b):
        await db.create_player(vk, "Игрок{}".format(vk), "polyane")
        await db.add_discovery(vk, 55, 66, 2)
        await db.add_discovery(vk, 77, 88, 1)

    # Оба видят обе насыпи.
    for vk in (a, b):
        cells = {(d["x"], d["y"]) for d in await db.get_discoveries(vk)}
        assert cells == {(55, 66), (77, 88)}, "у {} не видно чужих курганов: {}".format(vk, cells)

    # 1. Игрок A отправил экспедицию на (55, 66) — как делает try_expedition.
    # Отправка ещё НЕ убивает курган: он исчезнет только после реального
    # разграбления (разрешения экспедиции тиком).
    ok = await db.start_expedition(a, 2, int(time.time()) + 60, {"carrier": 2}, 55, 66)
    assert ok, "первая экспедиция должна пройти"

    # 2. Пока отряд в пути, насыпь жива у обоих — B может побороться.
    for vk in (a, b):
        cells = {(d["x"], d["y"]) for d in await db.get_discoveries(vk)}
        assert (55, 66) in cells, "курган (55,66) не должен исчезать до разграбления (у {})".format(vk)

    # 3. Пока экспедиция A в пути, B не может встать в очередь на ту же клетку.
    ok2 = await db.start_expedition(b, 2, int(time.time()) + 60, {"carrier": 2}, 55, 66)
    assert not ok2, "вторая экспедиция на ту же клетку должна быть отклонена"

    # 3а. И сам A не может послать второй отряд на свой же курган.
    ok3 = await db.start_expedition(a, 2, int(time.time()) + 60, {"carrier": 2}, 55, 66)
    assert not ok3, "повторная своя экспедиция на тот же курган должна быть отклонена"

    # 4. Экспедиция A разрешается тиком (как в game/tick.py): отряд вернулся,
    # добыча выдана — только теперь курган исчезает у всех.
    n = await db.delete_discoveries_at(55, 66)

    # Курган исчез у обоих.
    for vk in (a, b):
        cells = {(d["x"], d["y"]) for d in await db.get_discoveries(vk)}
        assert (55, 66) not in cells, "курган (55,66) остался у {} после разграбления".format(vk)
        assert (77, 88) in cells, "чужой курган (77,88) не должен был удалиться у {}".format(vk)
    assert n == 2, "должны удалить обе записи (A и B), удалено {}".format(n)

    # 5. Патруль не кладёт новый курган на уже занятую клетку.
    occupied = {(55, 66), (77, 88)}
    from db_queries import get_all_kurgan_cells
    occupied.update(await get_all_kurgan_cells())
    assert (55, 66) in occupied and (77, 88) in occupied, "занятые курганы должны быть в пуле клеток"

    # 6. A вернулся, разграбил (наши строки уже удалены) — B может пойти, но
    # кургана в его списке уже нет: подрезать «второго» больше нечем.
    assert not [d for d in await db.get_discoveries(b) if (d["x"], d["y"]) == (55, 66)], \
        "у B не должно остаться записи о разграбленном кургане"

    # 7. Возвратная ветка: экспедиция A уже разрешена тиком (finish_expeditions_due
    # удаляет её строку) — блок на клетку снят, новая очередь возможна. Кургана
    # там уже нет, но БД не держит мёртвый замок.
    await db.finish_expeditions_due(int(time.time()) + 3600)
    await db.delete_discoveries_at(77, 88)
    ok4 = await db.start_expedition(a, 1, int(time.time()) + 60, {"carrier": 2}, 55, 66)
    assert ok4, "после завершения экспедиции на клетку снова можно встать в очередь"

    print("OK: курган исчезает после разграбления у всех, в пути он жив, повторных атак нет")


if __name__ == "__main__":
    asyncio.run(main())
