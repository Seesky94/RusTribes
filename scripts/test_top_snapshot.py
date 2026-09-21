# -*- coding: utf-8 -*-
"""Ратные списки: снапшот раз в 24 часа.

Топ не пересчитывается на каждом тапе: за сутки список стабилен,
после 24 часов пересчитывается заново.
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


class Msg:
    def __init__(self, vk, text):
        self.from_id = str(vk)
        self.text = text
        self.answers = []

    async def answer(self, text, **kwargs):
        self.answers.append(text)


async def press(vk, text):
    msg = Msg(vk, text)
    await m.route_message(msg)
    return msg


async def set_rating(vk, points):
    """Славу даёт добытое серебро (а не остаток в казне), его и ставим."""
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("UPDATE players SET silver_earned = ? WHERE vk_id = ?", (points, vk))
        await d.commit()


async def force_stale_snapshot():
    """Ставим снапшоту возраст больше суток, чтобы топ пересчитался."""
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute(
            "UPDATE top_snapshot SET updated_at = ? WHERE id = 1",
            (int(time.time()) - 86400 - 60,),
        )
        await d.commit()


async def main():
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), 'top_snapshot.db')
    await db.init_db()
    await db.create_player(101, 'А', 'polyane')
    await db.create_player(102, 'Б', 'slovene')
    await set_rating(101, 200)   # рейтинг = 200
    await set_rating(102, 0)     # рейтинг = 0

    # 1. Первый запрос — считает и сохраняет снапшот, показывает пометку.
    # Кнопка «🏆 Списки» теперь подраздел, города — в нём (21.09).
    out1 = await press(101, '🏰 Города')
    text1 = ' '.join(out1.answers)
    assert 'Ратные списки' in text1 and 'Обновляются раз в сутки' in text1, text1
    assert '1. 🏰' in text1 and 'А' in text1.split('1. 🏰')[1][:20], text1

    # 2. В течение суток топ стабилен, даже если лидер сменился.
    await set_rating(102, 600)   # Б теперь сильнее (600 > 200)
    out2 = await press(101, '🏰 Города')
    text2 = ' '.join(out2.answers)
    assert text1 == text2, 'снапшот пересчитался раньше 24 часов!'
    print('1. за сутки топ не меняется, хотя лидер сменился: OK')

    # 3. После 24 часов — пересчёт: новый лидер на первом месте.
    await force_stale_snapshot()
    out3 = await press(101, '🏰 Города')
    text3 = ' '.join(out3.answers)
    lines3 = text3.split('\n')
    names = [ln for ln in lines3 if ln.startswith(('1. 🏰', '2. 🏰'))]
    ratings = [int(ln.strip().split('⭐ ')[1]) for ln in lines3 if ln.strip().startswith('⭐')]
    assert len(names) == 2 and len(ratings) == 2, text3
    assert 'Б' in names[0] and ratings[0] > ratings[1], text3
    print('2. после 24 часов топ пересчитался, новый лидер первый: OK')

    # 4. Снапшот переживает перезапуск: читается из БД, а не из памяти.
    snap = await db.get_tops_snapshot()
    assert snap and snap['players'], snap
    assert abs(int(time.time()) - snap['updated_at']) < 60, snap
    print('3. снапшот лежит в БД: OK')

    print('\nТЕСТЫ СНАПШОТА ТОПА ПРОЙДЕНЫ')


asyncio.run(main())