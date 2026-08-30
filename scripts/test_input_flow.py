# -*- coding: utf-8 -*-
import asyncio, os, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import db
import main as m

class Msg:
    def __init__(self,vk,text): self.from_id=str(vk); self.text=text; self.answers=[]
    async def answer(self,text,**kwargs): self.answers.append(text)

async def press(vk,text):
    msg=Msg(vk,text); await m.route_message(msg); return '\n'.join(msg.answers)

async def main():
    db.DB_PATH=os.path.join(tempfile.mkdtemp(),'input.db'); await db.init_db()
    vk=994001; await db.create_player(vk,'Тест','polyane'); await db.set_coords(vk,50,50)
    out=await press(vk,'братчина создать')
    assert 'Напиши название' in out
    assert await db.get_player(vk)
    out=await press(vk,'')
    assert out == ''
    out=await press(vk,'Назад')
    out=await press(vk,'братчина создать Тестовая')
    assert 'Тестовая' in out
    await db.set_menu(vk,'settings')
    out=await press(vk,'переименовать')
    assert 'название' in out.lower()
    out=await press(vk,'Новгород')
    assert 'новгород' in out.lower() or 'переименовано' in out.lower()
    print('input flow: OK')

asyncio.run(main())
