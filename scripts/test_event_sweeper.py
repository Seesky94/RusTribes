# -*- coding: utf-8 -*-
"""Случайные события: старые игроки (без записи в event_log) получают расписание
и первое событие; событие реально доходит до игрока (notify) и перепланируется."""

import asyncio
import os
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import aiosqlite
import db
import game.sweepers as sw


async def main():
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_events.db")
    await db.init_db()
    vk = 999400
    await db.create_player(vk, "Тест", "polyane")

    # Имитация «старого» игрока, созданного до введения расписания событий.
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("DELETE FROM event_log WHERE vk_id = ?", (vk,))
        await d.commit()
    assert vk not in await db.get_event_candidates(int(time.time()))

    # 1. Ленивая инициализация: игрок без расписания попадает в список.
    assert vk in await db.get_eventless_players(), "игрок без расписания не найден"

    # 2. То, что делает event_sweeper при каждом проходе, выдаёт расписание.
    now = int(time.time())
    for v in await db.get_eventless_players():
        await db.reschedule_event(v, now + 60)
    assert vk not in await db.get_eventless_players(), "расписание не выдано"
    assert vk in await db.get_event_candidates(now + 61), "кандидат не созрел"

    # 3. Само событие: notify перехватываем, событие приходит и перепланируется.
    sent = []

    async def fake_notify(vk_id, text, **kw):
        sent.append((vk_id, text))

    sw.notify = fake_notify
    await sw._fire_event(vk, now)
    assert sent and sent[0][0] == vk and sent[0][1], "событие не доставлено: %r" % sent
    assert vk not in await db.get_event_candidates(now), "событие не перепланировано"

    # 4. Повторный проход больше не считает игрока «без расписания».
    assert vk not in await db.get_eventless_players()
    print("события: расписание старым игрокам выдаётся, событие доставляется: OK")
    print("пример доставленного:", sent[0][1][:60], "...")

    # --- Баланс: находки растут с развитием, потери — проценты от запасов ---
    from game.events import apply_event
    player = await db.get_player(vk)
    # Ярмарка: топ (scale 5) получает минимум 1000 золота, новичок — до 400.
    big, small = apply_event("fair", player, 0, 5)[1]["gold"], apply_event("fair", player, 0, 1)[1]["gold"]
    assert big >= 1000 and small <= 400 and big >= small * 2.5, (big, small)
    # Воры: крадут 2–5% золота, а не фиксированную сумму — топу ощутимо, но не разоряет.
    rich = dict(player)
    rich["gold"] = 100000
    lost = -apply_event("thieves", rich, 0, 1)[1]["gold"]
    assert 2000 <= lost <= 5000, lost
    # Град: не больше 5% еды.
    grain = dict(player)
    grain["grain"] = 10000
    lost = -apply_event("hail", grain, 0, 1)[1]["grain"]
    assert lost <= 500, lost
    # Странники: наука не растёт с масштабом — топ не получает месяцы изучения за раз.
    sp_small = apply_event("pilgrims", player, 0, 1)[3]
    sp_big = apply_event("pilgrims", player, 0, 5)[3]
    assert 1 <= sp_small <= 10 and 1 <= sp_big <= 10, (sp_small, sp_big)
    print("баланс: находки масштабируются (×1..×5), потери — проценты от запасов: OK")

    # --- Частота и тексты ---
    import config
    from game.events import EVENTS
    assert config.EVENT_MIN_GAP_SEC >= 4 * 3600, config.EVENT_MIN_GAP_SEC
    assert config.EVENT_MAX_GAP_SEC >= config.EVENT_MIN_GAP_SEC
    # «Тихий день» присылал весть ни о чём — такого события больше нет.
    assert all(e.code != "quiet" for e in EVENTS), EVENTS
    # Странники говорят дело, а не «учили своему».
    text = apply_event("pilgrims", player, 0, 1)[0]
    assert "учили своему" not in text and "Науки +" in text, text
    print("частота: 4–8 часов; тексты событий без уточнений: OK")

    # --- Караван у ворот: охрана по силам, добыча названа (22.11) ------------
    # За неделю 14–21.11 пришло 109 предложений и не было ни одного налёта:
    # охрана выходила сильнее конницы, а о добыче весть молчала. Типичный
    # игрок — Городище 5 и три сотни всадников: он должен бить охрану на
    # любом жребии, а слабый — видеть в вести правду о своих силах.
    import game.events as events_mod
    import config
    from game.estates import attack_power

    vk2 = 999402
    await db.create_player(vk2, "Купец", "polyane")
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("UPDATE buildings SET level=5 WHERE vk_id=? AND code='gorodishe'",
                        (vk2,))
        await d.commit()
    await db.add_army(vk2, "cavalry", 300)
    caravan = next(e for e in events_mod.EVENTS if e.code == "caravan")
    real_pick = events_mod.pick_event

    def _roll_caravan():
        return caravan

    events_mod.pick_event = _roll_caravan
    try:
        sent.clear()
        await sw._fire_event(vk2, now)
        text = sent[0][1]
        assert "Охрана — примерно" in text, text
        assert "Добыча: Золото +" in text, text
        assert "конница (300 всадников) охрану осилит" in text, text

        # Охрана и добыча на всех жребиях: слабее типичной конницы и дороже
        # прежнего обоза (было 400–900 золота × уровень).
        power = attack_power({"cavalry": 300})
        for _ in range(30):
            guards, loot = events_mod.caravan_offer(5)
            assert guards <= power, (guards, power)
            # Было 2000–4500 золота и 600–1500 прочего добра.
            assert loot["gold"] >= 3000, loot
            assert max(v for k, v in loot.items() if k != "gold") >= 1000, loot
        assert config.CARAVAN_GUARDS[1] * 5 <= power, (config.CARAVAN_GUARDS, power)

        # Своих сил не хватает — весть говорит это прямо, до налёта.
        await db.add_army(vk2, "cavalry", -250)
        sent.clear()
        await sw._fire_event(vk2, now)
        assert "коннице (50 всадников) охрана не по силам" in sent[0][1], sent[0][1]
    finally:
        events_mod.pick_event = real_pick
    print("караван: 300 всадников бьют охрану на любом жребии, добыча названа, "
          "слабая конница предупреждена: OK")


if __name__ == "__main__":
    asyncio.run(main())