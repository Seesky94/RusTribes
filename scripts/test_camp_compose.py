# -*- coding: utf-8 -*-
import asyncio, os, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import db
import main as m

class Msg:
    def __init__(self, vk, text): self.from_id=str(vk); self.text=text; self.answers=[]
    async def answer(self, text, **kwargs): self.answers.append(text)

async def main():
    db.DB_PATH=os.path.join(tempfile.mkdtemp(), 'camp_compose.db')
    await db.init_db()
    vk=991101
    await db.create_player(vk, 'Тест', 'polyane')
    await db.set_coords(vk, 50, 50)
    await db.set_army(vk, {'melee': 20, 'carrier': 30})
    await db.spawn_camp(52, 52, 100)
    msg=Msg(vk, '🔥 Лагерь 52 52')
    await m.route_message(msg)
    msg=Msg(vk, '⚔ Выбрать войско 52 52')
    await m.route_message(msg)
    assert 'выбери состав' in ' '.join(msg.answers).lower()
    msg=Msg(vk, 'лагерь поход 52 52 пехота 5 обозники 3')
    await m.route_message(msg)
    march=await db.get_march(vk)
    assert march and march['army'] == {'melee': 5, 'carrier': 3}, march
    assert (await db.get_army(vk)) == {'melee': 15, 'carrier': 27}
    print('camp compose: OK')

asyncio.run(main())
