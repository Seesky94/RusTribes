# -*- coding: utf-8 -*-
import asyncio, os, sys, tempfile, json, time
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
    p=await db.get_player(vk)
    msg=await press(vk,'карта 50 50')
    assert msg.keyboards[-1]
    for button, marker, menu in [('⛏ Мелкий курган ур.1 (51;51)','Мелкий курган','kurgan'),('🏞 Вырубка ур.1 53 53','Вырубка','estate'),('🔥 Лагерь 52 52','Лагерь ватаги','camp')]:
        msg=await press(vk,button)
        assert marker in ' '.join(msg.answers), (button,msg.answers)
        assert await db.get_player(vk)
        back=await press(vk,'Назад')
        assert 'Карта мира' in ' '.join(back.answers), (button,back.answers)
        assert '50–59' in ' '.join(back.answers), (button,back.answers)
    print('map object buttons and back: OK')

asyncio.run(main())
