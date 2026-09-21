"""Гарнизоны вне города: игрок видит, ГДЕ стоит рать и как её вернуть.

Жалоба из фидбека: «Отправил подмогу члену братчины — нет нигде информации,
ни где мои войска, ни как их вернуть». Экран Армии показывал лишь сумму
войск вне города, а кнопка возврата жила только в карточке своего владения,
куда у чужого города не попасть.
"""
import asyncio
import json
import os
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import aiosqlite

import db
import main as game_main


class Msg:
    def __init__(self, vk_id, text=""):
        self.from_id = str(vk_id)
        self.text = text
        self.answers = []
        self.answers_kwargs = []

    async def answer(self, text, **kwargs):
        self.answers.append(text)
        self.answers_kwargs.append(kwargs)


def last_keyboard(m):
    for kwargs in reversed(m.answers_kwargs):
        if kwargs.get("keyboard"):
            return kwargs["keyboard"]
    return None


def kb_labels(kb):
    """Тексты кнопок обычной клавиатуры ВК (JSON)."""
    if isinstance(kb, str):
        kb = json.loads(kb)
    labels = []
    for row in (kb or {}).get("buttons", []):
        for btn in row:
            labels.append(btn.get("action", {}).get("label", ""))
    return labels


async def send(vk, text):
    m = Msg(vk, text)
    await game_main.route_message(m)
    return " ".join(m.answers)


async def main():
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_army_garrison.db")
    await db.init_db()
    va, vb = 999101, 999102
    await db.create_player(va, "Князь А", "polyane")
    await db.create_player(vb, "Князь Б", "polyane")
    await db.set_coords(va, 20, 20)
    await db.set_coords(vb, 22, 22)
    async with aiosqlite.connect(db.DB_PATH) as d:
        for vk in (va, vb):
            await d.execute("DELETE FROM armies WHERE vk_id=?", (vk,))
        await d.commit()

    # Одна братчина на двоих: подмога брату — обычный путь гарнизона.
    clan_id = await db.create_clan(va, "Медведи")
    await db.join_clan(vb, clan_id)
    assert await db.get_member_clan(vb) is not None

    # 1. Подмога брату: марш → гарнизон встал в его городе.
    await db.add_army(va, "melee", 40)
    m = Msg(va, "")
    await game_main.try_reinforce(
        m, game_main._as_dict(await db.get_player(va)), 22, 22, full=True)
    assert await db.get_march(va) is not None, "подмога брату не началась"
    from game import sweepers as sw
    marches = await db.finish_marches_due(int(time.time()) + 10 ** 9)
    assert len(marches) == 1, marches
    await sw._process_march(marches[0])
    garrisons = await db.get_own_garrisons(va)
    assert len(garrisons) == 1 and (garrisons[0]["x"], garrisons[0]["y"]) == (22, 22), garrisons
    print("1. подмога брату встала гарнизоном в (22, 22): OK")

    # 2. Раздел «Армия» — подменю из трёх кнопок; скорость хода в него
    #    больше не вываливается — она живёт только в карточке юнита.
    from screens.army import send_army_menu, send_hire_menu, send_garrisons_menu, send_unit_card
    player = game_main._as_dict(await db.get_player(va))
    hub = Msg(va, "")
    await send_army_menu(hub, player)
    hub_text = "\n".join(hub.answers)
    hub_labels = kb_labels(last_keyboard(hub))
    assert hub_labels == ["⚔ Найм", "🏠 Гарнизоны", "⚔ Витязи", "Назад"], hub_labels
    assert "Скорость хода" not in hub_text, hub_text
    hire = Msg(va, "")
    await send_hire_menu(hire, player)
    hire_text = "\n".join(hire.answers)
    assert "Скорость хода" not in hire_text, hire_text
    card = Msg(va, "")
    await send_unit_card(card, player, "melee")
    assert "👟 Скорость: 10" in "\n".join(card.answers)
    print("2. «Армия» — подменю, скорость хода только в карточке юнита: OK")

    # 2a. Экран «Гарнизоны»: координаты, место (город братчины) и кнопка возврата.
    msg = Msg(va, "")
    await send_garrisons_menu(msg, player)
    text = "\n".join(msg.answers)
    assert "(22, 22)" in text, text
    assert "город братчины «Медведи»" in text, text
    assert "Стоят гарнизоном" in text, text
    assert "Пехота ×40" in text, text
    # Экран подсказывает и командный отзыв конкретного гарнизона.
    assert "«вернуть гарнизон X Y»" in text, text
    assert "«вернуть все гарнизоны»" in text, text
    labels = kb_labels(last_keyboard(msg))
    assert "🏠 Вернуть гарнизон 22 22" in labels, labels
    print("2a. «Гарнизоны» показывают (22, 22), город братчины, кнопку и команду возврата: OK")

    # 3. Карточка города братчины: видно свой гарнизон и есть возврат.
    m = Msg(va, "")
    await game_main.show_city_card(m, player, 22, 22)
    text = " ".join(m.answers)
    assert "🛡 Твой гарнизон здесь:\n  • Пехота ×40" in text, text
    labels = kb_labels(last_keyboard(m))
    assert "🏠 Вернуть мою подмогу 22 22" in labels, labels
    print("3. карточка города братчины: гарнизон виден и отзывается: OK")

    # 4. Нажатие кнопки возврата реально приводит рать домой.
    await send(va, "🏠 Вернуть гарнизон 22 22")
    assert await db.get_own_garrisons(va) == []
    assert (await db.get_army(va)).get("melee", 0) == 40
    print("4. кнопка возврата вернула 40 пехоты домой: OK")

    # 4a. Тот же отзыв текстом, без домика: так написано в подсказке и справке.
    await db.add_garrison(va, 22, 22, {"melee": 12})
    await send(va, "вернуть гарнизон 22 22")
    assert await db.get_own_garrisons(va) == [], "команда без домика должна отзывать"
    assert (await db.get_army(va)).get("melee", 0) == 52
    await db.add_garrison(va, 22, 22, {"melee": 8})
    await send(va, "вернуть все гарнизоны")
    assert await db.get_own_garrisons(va) == [], "«вернуть все гарнизоны» должно отзывать"
    assert (await db.get_army(va)).get("melee", 0) == 60
    print("4a. «вернуть гарнизон X Y» и «вернуть все гарнизоны» текстом: OK")

    # 5. Гарнизон во владении и на пустом месте — с понятной подписью.
    eid = await db.create_wild_estate(31, 31, "pastbische", 1, int(time.time()) + 86400 * 30)
    assert eid
    await db.claim_estate(eid, va)
    await db.add_garrison(va, 31, 31, {"melee": 7})
    await db.add_garrison(va, 40, 40, {"ranged": 3})
    msg = Msg(va, "")
    await send_garrisons_menu(msg, game_main._as_dict(await db.get_player(va)))
    text = "\n".join(msg.answers)
    assert "твоё владение" in text, text
    assert "покинутое место" in text, text
    print("5. гарнизон во владении и на пустом месте подписан: OK")

    # 6. Много гарнизонов — одна кнопка «вернуть все», и она работает.
    await db.add_garrison(va, 41, 41, {"melee": 1})
    await db.add_garrison(va, 42, 42, {"melee": 2})
    msg = Msg(va, "")
    await send_garrisons_menu(msg, game_main._as_dict(await db.get_player(va)))
    labels = kb_labels(last_keyboard(msg))
    assert "🏠 Вернуть все гарнизоны" in labels, labels
    await send(va, "🏠 Вернуть все гарнизоны")
    assert await db.get_own_garrisons(va) == []
    print("6. при многих гарнизонах «вернуть все» отозвал всех: OK")

    print("\nТЕСТ ГАРНИЗОНОВ НА ЭКРАНЕ АРМИИ ПРОЙДЕН")


asyncio.run(main())
