# -*- coding: utf-8 -*-
import asyncio, os, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import aiosqlite
import db
import main as m

class Msg:
    def __init__(self, vk, text): self.from_id=str(vk); self.text=text; self.answers=[]; self.keyboards=[]
    async def answer(self, text, **kwargs): self.answers.append(text); self.keyboards.append(kwargs.get('keyboard'))

async def press(vk, text):
    msg=Msg(vk,text); await m.route_message(msg); return msg

async def main():
    db.DB_PATH=os.path.join(tempfile.mkdtemp(), 'map_objects.db')
    await db.init_db(); vk=992001
    await db.create_player(vk,'Тест','polyane'); await db.set_coords(vk,50,50)
    await db.spawn_camp(52,52,100)
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute('INSERT INTO discoveries (vk_id,x,y,tier) VALUES (?,?,?,?)',(vk,51,51,1))
        await d.commit()
    await db.create_wild_estate(53,53,'vyrubka',1,int(time.time()) + 3600)
    # Курганы больше не дают кнопок на карте: они под «⛏ Курганы».
    from screens.map import kb_map_keyboard
    import json as _json
    kb = kb_map_keyboard([], [{'x':51,'y':51,'tier':1}], [], [])
    kb = _json.loads(kb) if isinstance(kb, str) else kb
    rows = [r for r in kb['buttons'] if r]
    flat = [b['action']['label'] for row in rows for b in row]
    assert not any('Мелкий курган' in lbl for lbl in flat), flat
    assert '⛏ Курганы' in flat, flat
    # Владения и лагеря по-прежнему кликабельны с карты.
    msg=await press(vk,'карта 50 50')
    assert msg.keyboards[-1]
    for button, marker, menu in [('🏞 Вырубка ур.1 53 53','Вырубка','estate'),('🔥 Лагерь 52 52','Лагерь ватаги','camp')]:
        msg=await press(vk,button)
        assert marker in ' '.join(msg.answers), (button,msg.answers)
        back=await press(vk,'Назад')
        assert 'Карта мира' in ' '.join(back.answers), (button,back.answers)
        assert '50–59' in ' '.join(back.answers), (button,back.answers)
    # Курган открывается из списка «⛏ Курганы»: «Назад» — в список.
    out=await press(vk,'⛏ Курганы')
    assert 'Курганы — разведано' in ' '.join(out.answers), out.answers
    msg=await press(vk,'1 ⛏ Мелкий курган ур.1 (51;51)')
    assert 'Мелкий курган' in ' '.join(msg.answers), msg.answers
    back=await press(vk,'Назад')
    assert 'Курганы — разведано' in ' '.join(back.answers), back.answers
    # Курган по команде «курган X Y»: «Назад» — на карту.
    msg=await press(vk,'курган 51 51')
    assert 'Мелкий курган' in ' '.join(msg.answers), msg.answers
    back=await press(vk,'Назад')
    assert 'Карта мира' in ' '.join(back.answers), back.answers
    assert '50–59' in ' '.join(back.answers), back.answers
    print('kurgans: кнопок на карте нет, доступ через список и команду; владения/лагеря на месте: OK')

asyncio.run(main())
