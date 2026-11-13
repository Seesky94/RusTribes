# -*- coding: utf-8 -*-
"""События на карте: капище, залежь, деревня, гонка за местом и срок."""

import asyncio
import os
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import db
import screens.site as site_screen
from game.sites import SITE_TYPES
from game.worldmap import render_viewport


async def main():
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_sites.db")
    await db.init_db()
    vk = 999800
    await db.create_player(vk, "Тест", "polyane")
    await db.add_army(vk, "melee", 1000)
    now = int(time.time())

    assert set(SITE_TYPES) == {"village", "ambush", "shrine", "deposit"}
    print("1. четыре вида событий на месте: OK")

    # Капище: выбор науки, место исчезает, отряд идёт домой.
    shrine = await db.spawn_site("shrine", 50, 50, 0, {}, 20, 300, now + 3600)
    assert await db.get_site_at(50, 50)
    before = (await db.get_player(vk))["science_points"]
    m = await db.start_march(vk, 50, 50, {"melee": 1}, now - 1,
                             kind="site_science", target_kind="site",
                             target_id=shrine)
    await site_screen.resolve_site_action(m)
    after = (await db.get_player(vk))["science_points"]
    assert after >= before + 20, (before, after)
    assert await db.get_site(shrine) is None, "капище не исчезло"
    assert any(x["kind"] == "return" for x in await db.get_marches(vk)), "отряд не пошёл домой"
    print("2. капище: наука, исчезновение, возврат: OK")

    # Гонка: одно место достаётся только одному.
    second = await db.spawn_site("shrine", 51, 51, 0, {}, 5, 50, now + 3600)
    first_take = await db.take_site(second, now)
    second_take = await db.take_site(second, now)
    assert first_take and second_take is None, (first_take, second_take)
    print("3. гонка за местом: второй получает пусто: OK")

    # Залежь: добыча ограничена грузоподъёмностью отряда.
    deposit = await db.spawn_site("deposit", 60, 60, 0,
                                  {"iron": 10000}, 0, 0, now + 3600)
    await db.add_army(vk, "melee", 1000)
    m = await db.start_march(vk, 60, 60, {"melee": 100}, now - 1,
                             kind="site_mine", target_kind="site",
                             target_id=deposit)
    await site_screen.resolve_site_action(m)
    returns = [x for x in await db.get_marches(vk) if x["kind"] == "return"]
    assert returns, "обоз не пошёл домой"
    assert returns[-1]["loot"].get("iron", 0) < 10000, returns[-1]["loot"]
    assert await db.get_site(deposit) is None
    print("4. залежь: вывоз по грузоподъёмности: OK")

    # Деревня: бой с охраной, при победе место исчезает.
    await db.add_army(vk, "melee", 2000)
    village = await db.spawn_site("village", 70, 70, 1, {"grain": 100, "wood": 50},
                                  0, 0, now + 3600)
    m = await db.start_march(vk, 70, 70, {"melee": 2000}, now - 1,
                             kind="site_raid", target_kind="site",
                             target_id=village)
    await site_screen.resolve_site_action(m)
    assert await db.get_site(village) is None, "деревня не разорена"
    print("5. деревня: бой и разорение: OK")

    # Срок: просроченное место уходит.
    expired = await db.spawn_site("ambush", 80, 80, 10, {"gold": 10}, 0, 0, now - 1)
    assert await db.get_site(expired) is None
    await db.expire_sites(now)
    print("6. срок события: просроченное не отдаётся: OK")

    # Карта рисует знак события.
    frame = render_viewport(50, 50, {}, sites={(50, 50): "🕯"})
    assert "🕯" in frame, frame
    print("7. карта: знак события виден: OK")

    # Спавн: пустой мир получает событие, занятые клетки не трогаются.
    import game.sweepers as sw
    original = sw.random.random
    sw.random.random = lambda: 0.0
    try:
        await sw._replenish_sites()
    finally:
        sw.random.random = original
    assert await db.count_sites(now) >= 1, "событие не появилось"
    print("8. спавн: новое событие встало на карту: OK")

    # Капище: второй дар — золото.
    gold_site = await db.spawn_site("shrine", 56, 56, 0, {}, 0, 123, now + 3600)
    await db.add_army(vk, "melee", 1)
    gold_before = (await db.get_player(vk))["gold"]
    m = await db.start_march(vk, 56, 56, {"melee": 1}, now - 1,
                             kind="site_gold", target_kind="site",
                             target_id=gold_site)
    await site_screen.resolve_site_action(m)
    assert (await db.get_player(vk))["gold"] >= gold_before + 123
    print("9. капище: второй дар, золото: OK")

    # Засада: тот же бой, что у деревни, но своя метка.
    await db.add_army(vk, "melee", 2000)
    ambush = await db.spawn_site("ambush", 72, 72, 1, {"gold": 10}, 0, 0, now + 3600)
    m = await db.start_march(vk, 72, 72, {"melee": 2000}, now - 1,
                             kind="site_clear", target_kind="site",
                             target_id=ambush)
    await site_screen.resolve_site_action(m)
    assert await db.get_site(ambush) is None, "засада не обезврежена"
    print("10. засада: бой и обезвреживание: OK")

    # Кнопка «⛏ Добыть X Y» ведёт к залежи, а не в карточку кургана.
    await db.add_army(vk, "melee", 100)
    await db.spawn_site("deposit", 55, 55, 0, {"iron": 10}, 0, 0, now + 3600)
    from screens.router import _route_message

    class Msg:
        from_id = vk
        peer_id = 0
        text = "⛏ Добыть 55 55"

        def __init__(self):
            self.answers = []

        async def answer(self, text, **kwargs):
            self.answers.append(text)

    msg = Msg()
    await _route_message(msg)
    text = "\n".join(msg.answers)
    assert "Отряд выступил" in text, text
    assert "курган" not in text.lower(), text
    print("11. кнопка залежи не уходит в курган: OK")

    # Залежь: уходят носильщики под груз, а не вся рать, и состав виден
    # в вести о выступлении.
    await db.add_army(vk, "carrier", 40)
    await db.spawn_site("deposit", 57, 57, 0, {"iron": 200, "gold": 100}, 0, 0,
                        now + 3600)
    msg = Msg()
    msg.text = "⛏ Добыть 57 57"
    await _route_message(msg)
    text = "\n".join(msg.answers)
    mined = [x for x in await db.get_marches(vk)
             if x["kind"] == "site_mine" and (x["x"], x["y"]) == (57, 57)]
    assert mined, text
    assert mined[-1]["army"] == {"carrier": 3}, mined[-1]["army"]
    assert "Обозники ×3" in text, text
    print("12. залежь: носильщики под груз, состав в вести: OK")

    # Засада: бойцы с перевесом над охраной и обоз за добычей, а не вся рать.
    await db.add_army(vk, "melee", 3000)
    await db.spawn_site("ambush", 74, 74, 130, {"gold": 200, "iron": 40}, 0, 0,
                        now + 3600)
    msg = Msg()
    msg.text = "⚔ Обезвредить засаду 74 74"
    await _route_message(msg)
    text = "\n".join(msg.answers)
    cleared = [x for x in await db.get_marches(vk)
               if x["kind"] == "site_clear" and (x["x"], x["y"]) == (74, 74)]
    assert cleared, text
    squad = cleared[-1]["army"]
    assert squad.get("melee", 0) > 0, squad
    assert squad.get("carrier", 0) > 0, squad
    assert sum(squad.values()) < 400, squad
    print("13. засада: отряд против охраны, а не вся рать: OK")

    # Карточка называет отряд заранее — тем же расчётом, что и отправка.
    from screens.site import show_site_card

    await db.spawn_site("shrine", 53, 53, 0, {}, 7, 90, now + 3600)
    player = dict(await db.get_player(vk))
    for coords, want in (((53, 53), "Пехота ×1"), ((74, 74), "Пехота ×")):
        msg = Msg()
        await show_site_card(msg, player, *coords)
        card = "\n".join(msg.answers)
        assert "Пойдёт отряд" in card, card
        assert want in card, card
    # Залежь называет два пути: обоз и обоз с провожатыми.
    msg = Msg()
    await show_site_card(msg, player, 57, 57)
    card = "\n".join(msg.answers)
    assert "⚔ Без охраны:" in card and "⚔ С охраной:" in card, card
    assert "Обозники ×3" in card, card
    assert "Охрана" not in card, card
    print("14. карточка места говорит состав до нажатия: OK")

    # «С охраной» ведёт обоз с провожатыми.
    msg = Msg()
    msg.text = "⚔ Отправить отряд с охраной 57 57"
    await _route_message(msg)
    guarded = [x for x in await db.get_marches(vk)
               if x["kind"] == "site_mine" and (x["x"], x["y"]) == (57, 57)]
    assert guarded, msg.answers
    assert guarded[-1]["army"] == {"carrier": 3, "melee": 10}, guarded[-1]["army"]
    print("15. «с охраной» ведёт обоз с провожатыми: OK")

    # Свой состав: сколько назвал игрок, столько и уходит.
    await db.spawn_site("deposit", 59, 59, 0, {"iron": 100}, 0, 0, now + 3600)
    msg = Msg()
    msg.text = "залежь 59 59 обозники 2 пехота 3"
    await _route_message(msg)
    mine = [x for x in await db.get_marches(vk)
            if x["kind"] == "site_mine" and (x["x"], x["y"]) == (59, 59)]
    assert mine, msg.answers
    assert mine[-1]["army"] == {"carrier": 2, "melee": 3}, mine[-1]["army"]
    print("16. свой состав на место уходит как назван: OK")

    # «Другим отрядом» открывает выбор состава.
    msg = Msg()
    msg.text = "⚔ Другим отрядом 59 59"
    await _route_message(msg)
    text = "\n".join(msg.answers)
    assert "состав" in text, text
    assert "Формат:" in text and "залежь 59 59" in text, text
    print("17. «другим отрядом» открывает выбор состава: OK")

    # «Вся рать» — старый путь: уходит всё свободное войско.
    free_before = {s: c for s, c in (await db.get_army(vk)).items() if c > 0}
    msg = Msg()
    msg.text = "залежь 59 59 вся рать"
    await _route_message(msg)
    full = [x for x in await db.get_marches(vk)
            if x["kind"] == "site_mine" and (x["x"], x["y"]) == (59, 59)]
    assert len(full) >= 2, msg.answers
    assert full[-1]["army"] == free_before, (full[-1]["army"], free_before)
    print("18. «вся рать» уводит всё свободное войско: OK")

    # Слабому войску охраняемое место не по силам: отряд не выходит вовсе,
    # а карточка говорит это до нажатия.
    weak = 999801
    await db.create_player(weak, "Слабый", "polyane")
    await db.add_army(weak, "melee", 5)
    await db.spawn_site("ambush", 76, 76, 170, {"gold": 10}, 0, 0, now + 3600)
    from screens.site import show_site_card as _card

    weak_player = dict(await db.get_player(weak))
    card = Msg()
    await _card(card, weak_player, 76, 76)
    text = "\n".join(card.answers)
    assert "Охрана сильнее всего войска" in text, text
    assert "Пойдёт отряд" not in text, text
    tap = Msg()
    tap.from_id = weak
    tap.text = "⚔ Обезвредить засаду 76 76"
    await _route_message(tap)
    assert "Охрана сильнее всего войска" in "\n".join(tap.answers), tap.answers
    assert not await db.get_marches(weak), await db.get_marches(weak)
    print("19. слабому войску охраняемое место не по силам — отряд не выходит: OK")

    print("\nВСЁ: события на карте работают")
    await db.close_sessions()


if __name__ == "__main__":
    asyncio.run(main())
