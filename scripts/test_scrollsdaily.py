import asyncio
import tempfile
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import aiosqlite

import db
from game import scrolls as sc_mod
from game import worldmap
from game.achievements import ACHIEVEMENTS
from game.artefacts import artefact_bonuses


async def reset(vks):
    async with aiosqlite.connect(db.DB_PATH) as d:
        for vk in vks:
            for t in ("players", "buildings", "armies", "achievements", "buffs"):
                await d.execute(f"DELETE FROM {t} WHERE vk_id=?", (vk,))
        await d.commit()


async def main():
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_scrollsdaily.db")
    await db.init_db()
    vk = 999050
    await reset([vk])
    await db.create_player(vk, "Тест", "polyane")

    mult_mountain = worldmap.path_multiplier(0, 0, 40, 40)
    assert 0.7 <= mult_mountain <= 1.6
    t_flat = worldmap.travel_seconds(0, 0, 10, 10, base=90, per_dist=25)
    print(f"1. рельеф: средний множитель пути (0;0)->(40;40) = {mult_mountain:.2f}, "
          f"короткий путь 90+{25*14:.0f}*m = {t_flat}с")
    assert t_flat >= 90

    await db.set_buff(vk, "swift_feet", int(time.time()) + 3600)
    smult = await sc_mod.speed_mult(vk)
    t_fast = worldmap.travel_seconds(0, 0, 10, 10, base=90, per_dist=25, speed_mult=smult)
    print(f"2. свиток быстрых ног: {t_fast}с (обычно {worldmap.travel_seconds(0, 0, 10, 10, base=90, per_dist=25)}с)")
    assert t_fast <= worldmap.travel_seconds(0, 0, 10, 10, base=90, per_dist=25)

    first = await db.claim_daily(vk)
    assert first is not None and first[0] == 1
    again = await db.claim_daily(vk)
    assert again is None
    print(f"3. ежедневка: стрик {first[0]}, награда {first[1]}; повторно — None")

    p = await db.get_player(vk)
    s = {"wins": 3, "expeditions": 12, "artefacts": {}, "clan_id": None,
         "rating": 500}
    earned = []
    # Проверка одна на всех — та же, что в тике и на экране (game.achievements).
    from game.achievements import achievement_earned
    for a in ACHIEVEMENTS:
        if achievement_earned(a, s, p, await db.get_levels(vk), await db.get_army(vk),
                              await db.get_sciences(vk), 0):
            if await db.grant_achievement(vk, a["code"]):
                earned.append(a["title"])
    print(f"4. достижения по статам wins=3, exp=12: {earned}")
    assert "Первая кровь" in earned and "Кладоискатель" in earned
    have = await db.get_achievements(vk)
    assert len(have) == len(earned)

    await db.set_buff(vk, "harvest", int(time.time()) + 7200)
    hm = await sc_mod.harvest_mult(vk)
    assert abs(hm - 1.30) < 1e-9
    buffs = await db.get_active_buffs(vk)
    assert set(buffs) == {"swift_feet", "harvest"}
    print(f"5. активные свитки: {sorted(buffs)}")

    bonuses = artefact_bonuses({"obereg_okhoty": 3})
    assert abs(bonuses["carry"] - 1.30) < 1e-9
    print("6. оберег охотника ×3: обоз +30%")

    # 7. Свиток урожая усиливает приход в расчёте профиля (тот же, что в тике),
    # и свиток быстрых ног ускоряет боевой марш, а не только разведку.
    from game.tick import production_per_hour
    await db.start_construction(vk, "melnica", 2, int(time.time()) - 1)
    await db.finish_constructions(vk, int(time.time()))
    levels = await db.get_levels(vk)
    base = production_per_hour(levels, "polyane")
    boosted = production_per_hour(levels, "polyane", scroll_mult=1.30)
    assert boosted.get("grain", 0) > base.get("grain", 0), (base, boosted)
    print(f"7. свиток урожая: еда {base.get('grain', 0)} → {boosted.get('grain', 0)}/ч (+30%): OK")
    march_base = worldmap.travel_seconds(0, 0, 10, 10, base=90, per_dist=25)
    march_fast = worldmap.travel_seconds(0, 0, 10, 10, base=90, per_dist=25, speed_mult=smult)
    assert march_fast <= march_base * 0.65, (march_fast, march_base)
    print(f"8. быстрые ноги: марш {march_base}с → {march_fast}с (−40%): OK")

    # 9. Свиток берут впрок: сроки складываются, но запас не перерастает неделю.
    await reset([vk])
    await db.create_player(vk, "Тест", "polyane")
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("UPDATE players SET silver = 1000 WHERE vk_id = ?", (vk,))
        await d.commit()
    stock = sc_mod.SCROLL_BY_CODE["shield"]
    now = int(time.time())
    fit = sc_mod.MAX_STOCK_HOURS // stock.hours
    got = [await db.buy_buff(vk, stock.code, stock.cost, stock.hours, now,
                             max_hours=sc_mod.MAX_STOCK_HOURS)
           for _ in range(fit)]
    assert all(r == "ok" for r in got), got
    until = await db.get_buff_until(vk, stock.code)
    assert until - now >= fit * stock.hours * 3600, until - now
    over = await db.buy_buff(vk, stock.code, stock.cost, stock.hours, now,
                             max_hours=sc_mod.MAX_STOCK_HOURS)
    p = await db.get_player(vk)
    print(f"9. свиток впрок: запас {sc_mod.time_left(until)}, сверх недели — «{over}», "
          f"серебро {p['silver']}: OK")
    assert over == "full"
    assert p["silver"] == 1000 - stock.cost * len(got)
    # Тот же случай глазами игрока: ответ лавки — короткий факт (запас полон и
    # до каких пор), без пояснения «это предел — больше свиток не берут», и
    # серебро не списано. Гоняем настоящий обработчик покупки.
    from screens.scrolls import try_buy_scroll

    class _Msg:
        def __init__(self):
            self.sent = []

        async def answer(self, text, keyboard=None):
            self.sent.append(text)

    msg = _Msg()
    await try_buy_scroll(msg, dict(p), stock)
    answer = "\n".join(msg.sent)
    assert "предел" not in answer and "не берут" not in answer, answer
    assert "впрок полон" in answer, answer
    assert sc_mod.time_left(await db.get_buff_until(vk, stock.code)) in answer, answer
    assert (await db.get_player(vk))["silver"] == p["silver"], "серебро списано на пределе"
    print("9а. на пределе лавка говорит «{}»: OK".format(answer))

    # 10. Лавка обещает ровно столько, сколько покупка исполнит: запас считается
    # целыми сроками свитка, а не часами до потолка. Обещание проверяем живой
    # покупкой — сколько обещано, столько и покупается, а на пределе — отказ.
    await reset([vk])
    await db.create_player(vk, "Тест", "polyane")
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("UPDATE players SET silver = 100000 WHERE vk_id = ?", (vk,))
        await d.commit()
    now = int(time.time())
    for scroll in sc_mod.SCROLLS:
        assert await db.buy_buff(vk, scroll.code, scroll.cost, scroll.hours, now,
                                 max_hours=sc_mod.MAX_STOCK_HOURS) == "ok"
        until = await db.get_buff_until(vk, scroll.code)
        room = sc_mod.stock_room(until, scroll.hours, now)
        promise = sc_mod.stock_text(until, scroll.hours, now)
        if scroll.code == "shield":
            # 48 ч уже лежат, влезает ещё два срока — лавка говорит про 4 дня,
            # а не про «ещё на 1 д.», которую покупка отказывалась исполнить.
            # Ровные сутки не тянут за собой «0 ч».
            assert promise == "ещё 4 д.", promise
        got = [await db.buy_buff(vk, scroll.code, scroll.cost, scroll.hours, now,
                                 max_hours=sc_mod.MAX_STOCK_HOURS)
               for _ in range(room)]
        assert room > 0 and all(r == "ok" for r in got), (scroll.code, promise, got)
        over = await db.buy_buff(vk, scroll.code, scroll.cost, scroll.hours, now,
                                 max_hours=sc_mod.MAX_STOCK_HOURS)
        assert over == "full", (scroll.code, promise, over)
        print("10. {} ({} ч): обещано «{}» → куплено {} сроков, сверх — «{}», запас {}: OK".format(
            scroll.title, scroll.hours, promise, len(got), over,
            sc_mod.time_left(await db.get_buff_until(vk, scroll.code))))
    until = await db.get_buff_until(vk, "shield")
    assert sc_mod.stock_text(until, 48, now) == "больше не берут", until
    print("11. 48-часовой свиток на пределе шести суток: обещание не расходится с покупкой: OK")

    await reset([vk])
    print("\nТЕСТЫ СВИТКОВ/ЕЖЕДНЕВКИ/ДОСТИЖЕНИЙ/РЕЛЬЕФА ПРОЙДЕНЫ")


asyncio.run(main())

