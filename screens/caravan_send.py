# -*- coding: utf-8 -*-
"""Караван другому игроку: экран сбора и отправка.

Кнопка «📦 Караван X Y» стоит на карточке чужого города и чужой крепости, а
состав называют текстом: «караван 101 100 дерево 500 обозники 6 пехота 20» —
груз, возчики и охрана, как в походе. Правила и дорога живут в `game.caravan`;
здесь только экран и ответ игроку.
"""

import db
from game import caravan
from game.textfmt import headed
from vkbottle import Keyboard, Text
from screens.common import army_lines


async def show_caravan_compose(message, player, x, y) -> None:
    """Экран сбора: куда идёт караван и что унесут обозники."""
    x, y = int(x), int(y)
    city = await db.get_city_at(x, y)
    keep = None if city else await db.get_keep_at(x, y)
    if not city and not keep:
        await message.answer("Там пусто — каравану некуда идти.")
        return
    if city and int(city["vk_id"]) == int(player["vk_id"]):
        await message.answer("Самому себе караван не шлют.")
        return
    where = ("«{}»".format(city["city_name"]) if city
             else "крепость «{}»".format(keep["name"]))
    army = dict(await db.get_army(player["vk_id"]))
    carriers = int(army.get("carrier", 0) or 0)
    capacity = caravan.carriers_capacity({"carrier": carriers},
                                         await db.get_sciences(player["vk_id"]))
    lines = ["📦 Караван в {} ({},{})".format(where, x, y),
             "🧭 Обозников в городе: {} — унесут {}.".format(carriers, capacity)]
    if any(army.values()):
        lines.append(headed("⚔ Доступно войска:", army_lines(army)))
    else:
        lines.append("⚠ Доступного войска нет — всё в походах и гарнизонах.")
    lines.append("Формат: «караван {} {} дерево 500 обозники 6 пехота 20»".format(x, y))
    kb = Keyboard()
    kb.row().add(Text("Назад"))
    await message.answer("\n".join(lines), keyboard=kb.get_json())
    await db.set_menu(player["vk_id"], "caravan:{}:{}".format(x, y))


async def try_caravan(message, player, x, y, words) -> None:
    """Снаряжает караван: слово называет либо груз, либо род войск.

    Без состава открывает экран сбора — как «подмога X Y» и «атака X Y».
    """
    if not words:
        await show_caravan_compose(message, player, x, y)
        return
    cargo, army = caravan.split_pairs(words)
    _ok, answer = await caravan.send(player, x, y, cargo, army)
    await message.answer(answer)
