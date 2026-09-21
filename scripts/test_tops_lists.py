# -*- coding: utf-8 -*-
"""Подраздел «🏆 Списки»: четыре списка и один подраздел вместо одной выдачи.

Проверяем живые нажатия:
  * «🏆 Списки» открывает подраздел (не сразу рейтинг городов);
  * «🏰 Города» — слава городов с пометкой о суточном обновлении;
  * «🤝 Братчины» — слава участников, а не владельца братчины;
  * «⚔ Воеводы» — живые победы над соседями;
  * «🏅 Подвиги» — кто взял достижение первым;
  * «Назад» из списка ведёт обратно в подраздел.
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
    return "\n".join(msg.answers)


async def menu_of(vk):
    p = await db.get_player(vk)
    return p["menu"] or ""


async def set_rating(vk, points):
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("UPDATE players SET silver_earned = ? WHERE vk_id = ?", (points, vk))
        await d.commit()


async def main():
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), 'tops_lists.db')
    await db.init_db()
    await db.create_player(101, 'А', 'polyane')
    await db.create_player(102, 'Б', 'slovene')
    await set_rating(101, 200)
    await set_rating(102, 50)

    clan_id = await db.create_clan(101, 'Ратники')
    await db.join_clan(102, clan_id)

    # 1. Кнопка «Списки» — это подраздел с четырьмя списками.
    out = await press(101, '🏆 Списки')
    assert await menu_of(101) == 'tops', await menu_of(101)
    for expected in ('🏰 Города', '⚔ Воеводы', '🤝 Братчины', '🏅 Подвиги'):
        assert expected in out, (expected, out)
    print('1. «Списки» открывает подраздел с четырьмя списками: OK')

    # 2. Города: слава лидеров и пометка о суточном обновлении.
    out = await press(101, '🏰 Города')
    assert await menu_of(101) == 'tops:cities', await menu_of(101)
    assert 'Ратные списки' in out and 'Обновляются раз в сутки' in out, out
    assert '1. 🏰' in out and 'А' in out.split('1. 🏰')[1][:20], out
    print('2. «Города»: первым идёт старший по славе: OK')

    # 3. Братчины: слава — сумма участников, и оба участника в ней учтены.
    cities = await press(101, '🏰 Города')
    own = [int(ln.strip().split('⭐ ')[1])
           for ln in cities.split('\n') if ln.strip().startswith('⭐')]
    assert len(own) == 2, cities
    out = await press(101, '🤝 Братчины')
    assert await menu_of(101) == 'tops:clans', await menu_of(101)
    assert 'Ратники' in out and 'участников: 2' in out, out
    clan_rating = int(out.split('слава: ')[1].split(' ')[0])
    assert clan_rating == sum(own), (clan_rating, own, out)
    print('3. «Братчины»: слава братчины — сумма участников ({}): OK'.format(clan_rating))

    # 3b. Списки братчин живут сутками: смена славы внутри дня их не тронет.
    await set_rating(102, 9000)
    again = await press(101, '🤝 Братчины')
    assert again == out, 'снапшот братчин пересчитался раньше суток'
    print('3b. братчины держатся сутки, как и города: OK')

    # 4. Воеводы: живые победы, без снапшота.
    for _ in range(3):
        await db.add_win(102)
    out = await press(101, '⚔ Воеводы')
    assert await menu_of(101) == 'tops:warlords', await menu_of(101)
    assert 'Воеводы' in out and 'побед: 3' in out and 'Б' in out, out
    assert 'побед: 0' not in out, out
    print('4. «Воеводы»: победы видны сразу: OK')

    # 5. Подвиги: первый получивший достижение назван с датой.
    await db.grant_achievement(102, 'pervaya_krov')
    time.sleep(1.1)
    await db.grant_achievement(101, 'pervaya_krov')
    out = await press(101, '🏅 Подвиги')
    assert await menu_of(101) == 'tops:deeds', await menu_of(101)
    assert 'Подвиги мира' in out and 'Первая кровь' in out, out
    first_line = [ln for ln in out.split('\n') if 'Первая кровь' in ln][0]
    assert ' — Б (' in first_line, (first_line, out)
    print('5. «Подвиги»: первым назван тот, кто взял раньше: OK')

    # 6. «Назад» из списка возвращает в подраздел, а не в меню.
    await press(101, '🏰 Города')
    out = await press(101, 'Назад')
    assert await menu_of(101) == 'tops', (await menu_of(101), out)
    assert '🏆 Списки' in out, out
    print('6. «Назад» из списка ведёт в подраздел: OK')

    # 7. «Назад» из самого подраздела ведёт в «📋 Меню», а не в себя же.
    #    Подраздел открыт из меню, значит ход назад — туда.
    out = await press(101, 'Назад')
    assert await menu_of(101) == 'menu', (await menu_of(101), out)
    assert '📋 Меню' in out, out
    assert '🏰 Города' not in out, out
    print('7. «Назад» из подраздела ведёт в «📋 Меню»: OK')

    print('\nСПИСКИ: ПРОВЕРКИ ПРОЙДЕНЫ')


asyncio.run(main())
