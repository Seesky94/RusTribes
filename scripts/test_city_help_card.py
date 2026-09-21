# -*- coding: utf-8 -*-
"""Карточка союзного города: видно всю подмогу — свою и чужую, стоящую и в пути.

Игрок жаловался, что отправленная подмога «пропала»: на карточке города, куда
её послали, не было ни состава, ни срока прибытия. Теперь там строка о каждой
рати (состав, от кого, из какого города идёт, когда придёт) и кнопка
«🏠 Вернуть мою подмогу X Y», которая отзывает свою рать домой.
"""
import asyncio
import json
import os
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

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


async def send(vk, text):
    m = Msg(vk, text)
    await game_main.route_message(m)
    return "\n".join(m.answers)


def keyboard_text(msg) -> str:
    """Клавиатура последнего ответа — читаемым текстом (снимаем \\u-escape)."""
    if not msg.answers_kwargs:
        return ""
    kb = msg.answers_kwargs[-1].get("keyboard") or ""
    if isinstance(kb, str):
        try:
            kb = json.loads(kb)
        except ValueError:
            return kb
    return json.dumps(kb, ensure_ascii=False)


async def main():
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "city_help.db")
    await db.init_db()
    me, ally, helper, walker = 8801, 8802, 8803, 8804
    for vk, name, (x, y) in ((me, "Хозяин", (10, 10)), (ally, "Илья", (22, 22)),
                             (helper, "Помощник", (30, 30)), (walker, "Ходок", (40, 40))):
        await db.create_player(vk, name, "polyane")
        await db.set_coords(vk, x, y)
    await db.set_city_name(walker, "Засека")
    await send(me, "братчина создать Медведи")
    await send(ally, "братчина создать Волки")
    await send(me, "братчина союз Волки")
    await send(ally, "братчина союз принять Медведи")

    # Подмога у города союзника: чужая уже стоит, чужая ещё идёт, моя стоит.
    await db.add_garrison(helper, 22, 22, {"melee": 200})
    await db.add_garrison(me, 22, 22, {"melee": 50, "healer": 5})
    now = int(time.time())
    await db.start_march(walker, 22, 22, {"ranged": 30}, now + 600, kind="reinforce")

    m = Msg(me, "")
    await game_main.show_city_card(m, game_main._as_dict(await db.get_player(me)), 22, 22)
    text = "\n".join(m.answers)
    kb_txt = keyboard_text(m)
    assert "союзной братчины «Волки»" in text, text
    # 1. Вся подмога: чужая стоящая и идущая, и моя стоящая.
    assert "🛡 Стоит подмога от «Помощник»" in text and "Пехота ×200" in text, text
    assert "🛡 Твой гарнизон здесь" in text and "Пехота ×50" in text, text
    assert "🛡 Идёт подмога от «Ходок»" in text and "Стрелки ×30" in text, text
    # 2. Откуда придёт и когда: имя города отправителя плюс срок.
    assert "из «Засека»" in text, text
    assert "через " in text, text
    # 3. Кнопка отзыва своей подмоги — только когда моя рать там стоит.
    assert "Вернуть мою подмогу 22 22" in kb_txt, kb_txt
    # 4. Итоговая оборона: своё войско плюс чужая подмога, одной мощью —
    # но живой оценкой: точных чисел о чужом городе в игре нет нигде.
    assert "🛡 Оборона: около" in text and "мощь: около" in text, text
    assert "своё войско: " in text and "подмога: около" in text, text
    from game.raids import city_defense as _city_defense
    truth = await _city_defense(ally, 22, 22)
    for number in (truth["warriors"], truth["power"], truth["help_warriors"]):
        assert str(number) not in text, (number, text)
    print("1. карточка союзного города показывает всю подмогу со сроками: OK")

    # 1a. Оборона считается тем же числом, что и бой: войско владельца +
    # гарнизоны, без двойного счёта и без выдуманных множителей.
    from game.raids import city_defense, defense_power
    d = await city_defense(ally, 22, 22)
    own_ally = {s: c for s, c in (await db.get_army(ally)).items() if c}
    assert d["own_warriors"] == sum(own_ally.values()), (d, own_ally)
    assert d["help_warriors"] == 255, d["help_warriors"]
    assert d["warriors"] == d["own_warriors"] + 255, d
    expected = round(defense_power(d["army"], 0, learned=set()))
    assert d["power"] == expected, (d["power"], expected)
    print("1a. оборона города = defence_power(своё войско + подмога): OK")

    # 4. Моя подмога отзывается домой по кнопке-команде.
    out = await send(me, "🏠 вернуть мою подмогу 22 22")
    assert "возвращён домой" in out, out
    left = {int(g["owner_vk_id"]) for g in await db.get_garrisons_at(22, 22)}
    assert int(me) not in left, left
    assert int(helper) in left, "чужая подмога осталась на месте"
    print("2. «вернуть мою подмогу X Y» забирает свою рать, чужую не трогает: OK")

    # 5. Карточка города своей братчины ведёт себя так же: видно и чужую подмогу.
    await send(me, "братчина пригласить {}".format(helper))
    await send(helper, "братчина принять приглашение")
    await db.add_garrison(walker, 30, 30, {"melee": 120})
    m2 = Msg(me, "")
    await game_main.show_city_card(m2, game_main._as_dict(await db.get_player(me)), 30, 30)
    text2 = "\n".join(m2.answers)
    assert "это городище твоей братчины" in text2, text2
    assert "🛡 Стоит подмога от «Ходок»" in text2 and "Пехота ×120" in text2, text2
    assert "🛡 Оборона: около" in text2 and "подмога: около" in text2, text2
    print("3. карточка города своей братчины тоже водит подмогу: OK")

    # 3a. Чем лучше свой дозор, тем вернее оценка: та же карточка со своей
    # Гильдией разведчиков говорит уже почти в точности.
    await db.start_construction(me, "scout_guild", 10, 1)
    await db.finish_constructions(me, 2)
    m4 = Msg(me, "")
    await game_main.show_city_card(m4, game_main._as_dict(await db.get_player(me)), 30, 30)
    sharp = "\n".join(m4.answers)
    assert "почти" in sharp, sharp
    print("3a. со своей Гильдией разведчиков оценка точнее: OK")

    # 6. Своя карточка города: видна оборона с чужой подмогой и возврат своей
    #    рати из гарнизона.
    await db.add_garrison(helper, 10, 10, {"melee": 30})
    m3 = Msg(me, "")
    await game_main.show_city_card(m3, game_main._as_dict(await db.get_player(me)), 10, 10)
    text3 = "\n".join(m3.answers)
    kb3 = keyboard_text(m3)
    assert "твой город" in text3, text3
    assert "🛡 Оборона:" in text3 and "подмога: 30" in text3, text3
    assert "🛡 Подмога 10 10" in kb3 and "Назад" in kb3, kb3
    print("6. своя карточка города: оборона с подмогой и кнопки: OK")

    print("\nТЕСТ КАРТОЧКИ ПОДМОГИ ПРОЙДЕН")


asyncio.run(main())
