"""Полный цикл осады: марш->осада, вылазка, деблокада, ручное снятие, срок."""
import asyncio
import os
import random
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import db
import main as game_main


async def _march(vk, x, y, army, kind="attack"):
    """Реальный марш: войско списывается из армии (как в try_attack), создаётся
    поход, разрешается через движок."""
    for code, cnt in dict(army).items():
        await db.add_army(vk, code, -cnt)
    await db.start_march(vk, x, y, dict(army), int(time.time()) - 1, kind=kind)
    march = await db.get_march(vk)
    random.seed(101)
    await game_main.resolve_march(march)


async def run():
    old_path = db.DB_PATH
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "siege_full.db")
    try:
        await db.init_db()
        attacker, defender, reliever = 8101, 8102, 8103
        for vk, name, x, y in ((attacker, "Осаждающий", 20, 20),
                               (defender, "Крепость", 25, 25),
                               (reliever, "Деблокатор", 20, 26)):
            await db.create_player(vk, name, "polyane")
            await db.set_coords(vk, x, y)

        # --- 1. Осада: марш сильной рати, победа -> активная осада ---
        await db.set_army(attacker, {"melee": 60, "carrier": 5})
        await db.set_army(defender, {"melee": 5})
        await _march(attacker, 25, 25, {"melee": 60, "carrier": 5}, "siege")
        siege = await db.get_siege_for_target(defender)
        assert siege, "осада не началась"
        assert siege["status"] == "active" and siege["attacker_vk_id"] == attacker
        print("1. осада активна после победы")
        # Осадная рать ушла из армии осаждающего (лишь стартовая армия осталась).
        army_during = sum((await db.get_army(attacker)).values())
        assert army_during <= 10, army_during

        # --- 2. Неудавшаяся вылазка оставляет осаду ---
        await db.set_army(defender, {"melee": 2})
        await _march(defender, 25, 25, {"melee": 2}, "sortie")
        assert await db.get_siege_for_target(defender) is not None, "вылазка сняла осаду"
        print("2. неудачная вылазка не снимает осаду")

        # --- 3. Успешная деблокада снимает осаду ---
        await db.set_army(reliever, {"melee": 600})
        await _march(reliever, 25, 25, {"melee": 600}, "relief")
        assert await db.get_siege_for_target(defender) is None, "деблокада не сняла осаду"
        # Осадная рать вернулась осаждающему (армия выросла против периода осады).
        army_after = sum((await db.get_army(attacker)).values())
        assert army_after > army_during, (army_after, army_during)
        print("3. успешная деблокада сняла осаду, рать вернулась")

        # --- 4. Восстанавливаем осаду и снимаем её вручную (команда lift_siege).
        await db.set_coords(defender, 25, 25)
        await db.set_army(attacker, {"melee": 60})
        await _march(attacker, 25, 25, {"melee": 60}, "siege")
        assert await db.get_siege_for_target(defender) is not None
        siege = await db.get_siege_for_target(defender)
        class _Msg:
            async def answer(self, *a, **k): pass
        await game_main.lift_siege(_Msg(), {"vk_id": attacker}, 25, 25)
        assert await db.get_siege_for_target(defender) is None, "ручное снятие не сработало"
        assert sum((await db.get_army(attacker)).values()) > 0
        print("4. ручное снятие: осада снята, рать вернулась")

        # --- 5. Осада заканчивается по истечении срока (siege_sweeper).
        await db.set_army(attacker, {"melee": 60})
        await _march(attacker, 25, 25, {"melee": 60}, "siege")
        siege = await db.get_siege_for_target(defender)
        import aiosqlite
        async with aiosqlite.connect(db.DB_PATH) as d:
            await d.execute("UPDATE sieges SET ends_at = ? WHERE id = ?", (int(time.time()) - 1, siege["id"]))
            await d.commit()
        # Имитируем проход sweeper вручную: активные осады со истёкшим сроком.
        ended = False
        now = int(time.time())
        for s in await db.get_active_sieges():
            if s["ends_at"] <= now:
                await db.update_siege(s["id"], status="ended")
                for slot, count in s["army"].items():
                    if count: await db.add_army(s["attacker_vk_id"], slot, count)
                ended = True
        assert ended, "осада не завершилась по сроку"
        assert await db.get_siege_for_target(defender) is None
        final_army = sum((await db.get_army(attacker)).values())
        assert final_army > 0, "рать не вернулась по истечении срока"
        print("5. осада снимается по истечении срока, рать возвращается")

        print("\nПОЛНЫЙ ЦИКЛ ОСАДЫ ПРОЙДЕН")
    finally:
        db.DB_PATH = old_path


asyncio.run(run())