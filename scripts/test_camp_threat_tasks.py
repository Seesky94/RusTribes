# -*- coding: utf-8 -*-
import asyncio, os, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import db
import main as m
from game import raids as raid_mod

class Msg:
    def __init__(self,vk,text): self.from_id=str(vk); self.text=text; self.answers=[]
    async def answer(self,text,**kwargs): self.answers.append(text)

async def main():
    db.DB_PATH=os.path.join(tempfile.mkdtemp(),'threat.db')
    await db.init_db(); vk=993001
    raid_mod.MIN_PLAYER_AGE_HOURS = 0  # игрок только создан — без этого он не кандидат набега
    await db.create_player(vk,'Тест','polyane'); await db.set_coords(vk,50,50)
    await db.spawn_camp(55,55,100)
    msg=Msg(vk,'текущие дела'); await m.route_message(msg)
    out='\n'.join(msg.answers)
    assert 'Город в зоне угрозы лагеря' in out
    assert '(55, 55)' in out
    await db.spawn_camp(100,100,100)
    msg=Msg(vk,'текущие дела'); await m.route_message(msg)
    out='\n'.join(msg.answers)
    assert '(100, 100)' not in out
    print('camp threat in tasks: OK')

asyncio.run(main())
