"""Команды рынка и караванов (текстовые обработчики)."""

import time

import config
import db
from game import worldmap
from screens.common import RES_TITLES, RES_ORDER, fmt_duration
from screens.market import send_market_menu


async def handle_market_sell(message, player, args):
    from game.market import RESOURCE_NAMES, market_max_price
    aliases = {v: k for k, v in RESOURCE_NAMES.items()}
    if len(args) != 3:
        await message.answer("Формат: «рынок выставить дерево 100 3».")
        return
    resource = aliases.get(args[0], args[0])
    if resource not in RES_ORDER or resource == "gold":
        await message.answer("На рынок можно выставлять дерево, еду, камень, железо или серебро.")
        return
    if not all(str(x).isdigit() for x in args[1:]):
        await message.answer("Количество и цена должны быть положительными числами.")
        return
    amount, price = int(args[1]), int(args[2])
    if amount <= 0 or price <= 0:
        await message.answer("Количество и цена должны быть положительными.")
        return
    cap = market_max_price(resource)
    if price > cap:
        await message.answer("Цена слишком высокая: для {} потолок {} золота за 1 ед.".format(
            RES_TITLES[resource], cap))
        return
    order_id = await db.create_market_order(player["vk_id"], resource, amount, price)
    if order_id == -1:
        await message.answer("У тебя уже выставлено максимум лотов ({}). Снять лот: «рынок снять <номер>».".format(config.MARKET_MAX_LOTS))
        return
    if not order_id:
        await message.answer("Недостаточно ресурса для выставления лота.")
        return
    await message.answer("🛒 Лот №{} выставлен: {} ×{} по {} золота.".format(order_id, RES_TITLES[resource], amount, price))
    await send_market_menu(message, player)


async def handle_market_buy(message, player, args):
    if len(args) != 2 or not all(x.isdigit() for x in args):
        await message.answer("Формат: «рынок купить НОМЕР КОЛИЧЕСТВО».")
        return
    order_id, amount = int(args[0]), int(args[1])
    if amount <= 0:
        await message.answer("Количество должно быть положительным.")
        return
    order = await db.get_market_order(order_id)
    if not order or int(order["seller_vk_id"]) == int(player["vk_id"]):
        await message.answer("Лот недоступен или это твой лот.")
        return
    amount = min(amount, order["remaining"])
    # Доставка: обозники (вместимость 50) + охрана до 10% войска.
    army = await db.get_army(player["vk_id"])
    # Походное войско уже списано из армии города — обоз дома свободен.
    free = dict(army)
    carriers_needed = max(1, -(-amount // 50))
    free_carriers = int(free.get("carrier", 0))
    if free_carriers < carriers_needed:
        await message.answer(
            "Для доставки {} ед. нужно {} обозников (вместимость 50). Сейчас свободно {}.".format(
                amount, carriers_needed, free_carriers))
        return
    escort = {}
    pool = int(0.10 * sum(free.get(s, 0) for s in free if s != "carrier"))
    for slot in ("melee", "cavalry", "ranged"):
        take = min(free.get(slot, 0), pool)
        if take > 0:
            escort[slot] = take
            pool -= take
    seller = await db.get_player(int(order["seller_vk_id"]))
    if not seller:
        await message.answer("Продавец исчез из этого мира.")
        return
    sent = {"carrier": carriers_needed}
    sent.update(escort)
    # Заявка на обоз и охрану ДО покупки: два нажатия подряд не выведут один
    # и тот же обоз дважды (во второй раз в городе уже нет ни обозников, ни
    # охраны). Покупка не удалась — войско возвращается домой.
    if not await db.take_army(player["vk_id"], sent):
        await message.answer("Обоз с охраной уже в пути — дождись доставки.")
        return
    ok, total, seller_id = await db.buy_market_order(player["vk_id"], order_id, amount)
    if not ok:
        await db.add_army_multi(player["vk_id"], sent)
        await message.answer("Лот недоступен, это твой лот или не хватает золота.")
        return
    from game import worldmap
    seller_x = seller["map_x"] if seller["map_x"] is not None else 100
    seller_y = seller["map_y"] if seller["map_y"] is not None else 100
    one_way = worldmap.travel_seconds(player["map_x"], player["map_y"], seller_x, seller_y,
                                      config.MARCH_BASE_ATTACK, config.MARCH_PER_DIST_ATTACK)
    await db.schedule_market_transport(player["vk_id"], seller_x, seller_y,
                                       {order["resource"]: amount}, sent,
                                       int(time.time()) + 2 * one_way)
    names = {"wood": "дерево", "grain": "еда", "stone": "камень",
             "iron": "железо", "gold": "золото", "silver": "серебро"}
    await message.answer(
        "✅ Куплено: {} ед. ({} золота). Обоз с охраной вышел за товаром — доставка через {}.".format(
            amount, total, fmt_duration(2 * one_way)))
    await send_market_menu(message, player)


async def handle_market_cancel(message, player, args):
    """«рынок снять <номер>» — продавец снимает свой лот; остаток возвращается."""
    if len(args) != 1 or not args[0].isdigit():
        await message.answer("Формат: «рынок снять <номер>».")
        return
    order_id = int(args[0])
    order = await db.get_market_order(order_id)
    if not order or int(order["seller_vk_id"]) != int(player["vk_id"]):
        await message.answer("Это не твой лот или его уже нет.")
        return
    rest = order["remaining"]
    await db.cancel_market_order(player["vk_id"], order_id)
    await message.answer("❌ Лот №{} снят с продажи{}.".format(
        order_id, ", возвращено {} {}".format(rest, RES_TITLES.get(order["resource"], order["resource"]).lower()) if rest else ""))
    await send_market_menu(message, player)


async def try_sell_dump(message, player, args):
    """«продать 100 дерево» — сбыть ресурс по бросовой цене."""
    from game.market import RESOURCE_NAMES, sell_gain
    from game.sciences import sell_gain_multiplier
    aliases = {v: k for k, v in RESOURCE_NAMES.items()}
    if len(args) != 2:
        await message.answer("Формат: «продать 100 дерево».")
        return
    num, word = (args[0], args[1]) if args[0].isdigit() else (args[1], args[0])
    if not num.isdigit():
        await message.answer("Формат: «продать 100 дерево».")
        return
    resource = aliases.get(word, word)
    amount = int(num)
    if amount <= 0:
        await message.answer("Количество должно быть положительным.")
        return
    learned = await db.get_sciences(player["vk_id"])
    gain = sell_gain(resource, amount, learned)
    if gain < 0:
        await message.answer("По бросовой цене скупают дерево, еду, камень и железо.")
        return
    gain = int(gain * sell_gain_multiplier(learned))
    if not await db.spend_resources(player["vk_id"], {resource: amount}):
        await message.answer("Не хватает {}.".format(RES_TITLES.get(resource, resource).lower()))
        return
    await db.add_gold(player["vk_id"], gain)
    await message.answer("🛒 Продано {} {} за {} золота.".format(
        amount, RES_TITLES.get(resource, resource).lower(), gain))


async def try_transfer(message, player, parts):
    """«дань X Y ресурс N» — отправить караван игроку на координатах."""
    from game.market import RESOURCE_NAMES
    aliases = {v: k for k, v in RESOURCE_NAMES.items()}
    if len(parts) < 5 or not parts[1].isdigit() or not parts[2].isdigit():
        await message.answer("Формат: «дань X Y ресурс N», например: дань 30 111 дерево 100.")
        return
    x, y = int(parts[1]), int(parts[2])
    resource = aliases.get(parts[3], parts[3])
    if resource not in RES_TITLES or not parts[4].isdigit():
        await message.answer("Формат: «дань X Y ресурс N», например: дань 30 111 дерево 100.")
        return
    amount = int(parts[4])
    if amount <= 0:
        await message.answer("Количество должно быть положительным.")
        return
    if await db.count_recent_transfers(player["vk_id"]) >= config.TRANSFER_MAX_PER_DAY:
        await message.answer("Много караванов за сутки (максимум {}). Повтори позже.".format(config.TRANSFER_MAX_PER_DAY))
        return
    target = await db.get_city_at(x, y)
    if not target:
        await message.answer("На ({},{}) нет города — каравану некому доставить дань.".format(x, y))
        return
    if int(target["vk_id"]) == int(player["vk_id"]):
        await message.answer("Самому себе караван не шлют.")
        return
    if not await db.spend_resources(player["vk_id"], {resource: amount}):
        await message.answer("Не хватает {}.".format(RES_TITLES.get(resource, resource).lower()))
        return
    dur = worldmap.travel_seconds(player["map_x"], player["map_y"], x, y,
                                  config.MARCH_BASE_REINFORCE, config.MARCH_PER_DIST_REINFORCE)
    await db.schedule_transfer(player["vk_id"], x, y, {resource: amount}, int(time.time()) + dur)
    await message.answer("🐎 Караван отправлен: {} {} → «{}» ({},{}). В пути {}.".format(
        amount, RES_TITLES.get(resource, resource).lower(), target["city_name"], x, y, fmt_duration(dur)))