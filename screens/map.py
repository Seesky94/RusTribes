"""Экраны карты, курганов и навигация «назад» по карте."""

from vkbottle import Keyboard, Text

import db
from game.buildings import storage_cap
from game.kurgans import TIERS, carry_capacity, recommend_expedition_army
from game.units import UNIT_BY_CODE


async def send_map(message, player, cx=None, cy=None):
    from game.worldmap import frame_bounds, render_viewport, biome_name, biome_square
    px = player.get('map_x')
    py = player.get('map_y')
    x0 = int(cx if cx is not None else (px if px is not None else 100))
    y0 = int(cy if cy is not None else (py if py is not None else 100))
    bx0, by0, bx1, by1 = frame_bounds(x0, y0)
    foreign = [c for c in await db.get_cities_in_area(bx0, by0, bx1, by1) if int(c['vk_id']) != int(player['vk_id'])]
    await db.cleanup_estates_in_area(bx0, by0, bx1, by1)
    estates = await db.get_estates_in_area(bx0, by0, bx1, by1)
    camps = await db.get_camps_in_area(bx0, by0, bx1, by1)
    discoveries = await db.get_discoveries(player['vk_id'])
    my_x = px if px is not None else 100
    my_y = py if py is not None else 100
    cities = {(c['map_x'], c['map_y']): True for c in foreign}
    kurgans = {(d['x'], d['y']): True for d in discoveries if bx0 <= d['x'] <= bx1 and by0 <= d['y'] <= by1}
    estate_marks = {(e['x'], e['y']): True for e in estates if bx0 <= e['x'] <= bx1 and by0 <= e['y'] <= by1}
    camp_marks = {(c['x'], c['y']): True for c in camps}
    viewport = render_viewport(bx0 + 5, by0 + 5, cities, home_xy=(my_x, my_y), kurgans=kurgans, estates=estate_marks, camps=camp_marks)
    visible_discoveries = [d for d in discoveries if bx0 <= d['x'] <= bx1 and by0 <= d['y'] <= by1]
    visible_estates = [e for e in estates if bx0 <= e['x'] <= bx1 and by0 <= e['y'] <= by1]
    kb = kb_map_keyboard(foreign, visible_discoveries, visible_estates, camps)
    header = '🗺 Карта мира — участок {}–{} × {}–{}\n'.format(bx0, bx1, by0, by1)

    coords = '📍 Центр: ({};{}) · биом: {} {}\n\n'.format(my_x, my_y, biome_name(my_y), biome_square(my_y))
    await message.answer(header + coords + viewport, keyboard=kb)
    await db.set_menu(player["vk_id"], 'map:{}:{}'.format(bx0, by0))


def kb_map_keyboard(foreign, kurgans, estates, camps=None):
    kb = Keyboard()
    kb.row().add(Text("⬅")).add(Text("⬆")).add(Text("➡"))
    kb.row().add(Text("⬇")).add(Text("🏠 домой"))
    kb.row().add(Text("🔍 Исследовать")).add(Text("⛏ Курганы"))
    for row in foreign or []:
        x, y = row.get("map_x"), row.get("map_y")
        if x is not None and y is not None:
            name = (row.get("city_name") or "Город")[:16]
            kb.row().add(Text("🏰 {} ({};{})".format(name, x, y)))
    for row in kurgans or []:
        tier = next((t for t in TIERS if t.tier == row.get("tier", 1)), TIERS[0])
        kb.row().add(Text("⛏ {} ур.{} ({};{})".format(tier.title, tier.tier, row["x"], row["y"])))
    for row in estates or []:
        from game.estates import TYPE_BY_CODE
        typ = TYPE_BY_CODE.get(row.get("type"))
        kb.row().add(Text("🏞 {} ур.{} {} {}".format(typ.title if typ else "Владение", row.get("tier", 1), row["x"], row["y"])))
    for row in camps or []:
        kb.row().add(Text("🔥 Лагерь {} {}".format(row["x"], row["y"])))
    kb.row().add(Text("Назад"))
    return kb.get_json()


async def show_kurgan_card(message, player, x, y, back="map"):
    discoveries = await db.get_discoveries(player["vk_id"])
    d = next((row for row in discoveries if row["x"] == int(x) and row["y"] == int(y)), None)
    if not d:
        await message.answer("Курган не найден среди разведанных. Отправь патруль.")
        return
    tier = next((t for t in TIERS if t.tier == d["tier"]), TIERS[0])
    army = await db.get_army(player["vk_id"])
    levels = await db.get_levels(player["vk_id"])
    storage = storage_cap(levels.get("kleti", {}).get("level", 0))
    rec = recommend_expedition_army(army, tier, storage)
    rec_txt = ", ".join("{} ×{}".format(UNIT_BY_CODE[k].title, v) for k, v in rec.items()) if rec else "нет доступного войска"
    text = ["⛏ {} ({},{})".format(tier.title, x, y), tier.desc, "🛡 Охрана: дикое племя", "Минимум воинов: {}".format(tier.min_army), "Рекомендуемый отряд: {}".format(rec_txt), "Грузоподъёмность: {}".format(carry_capacity(rec))]
    keyboard = Keyboard().row().add(Text("🚩 Отправить отряд {} {}".format(x, y))).add(Text("⚔ Всей армией {} {}".format(x, y))).row().add(Text("Назад"))
    await message.answer("\n".join(text), keyboard=keyboard.get_json())
    # Источник открытия карточки: список курганов или карта.
    vp = _menu_map_viewport(player)
    await db.set_menu(player["vk_id"], "kurgan:{}:{}:{}{}".format(x, y, back if back == "kurgans" else "map", ":map={}:{}".format(*vp) if vp else ""))


async def send_kurgans_menu(message, player):
    discoveries = await db.get_discoveries(player["vk_id"])
    lines = ["⛏ Курганы — разведано: {}".format(len(discoveries))]
    for i, d in enumerate(discoveries, 1):
        tier = next((t for t in TIERS if t.tier == d["tier"]), TIERS[0])
        lines.append("{}. {} ур.{} ({}, {})".format(i, tier.title, d["tier"], d["x"], d["y"]))
    keyboard = Keyboard()
    # VK ограничивает клавиатуру 10 строками; список остаётся компактным,
    # а полный доступ к точке сохраняется через «курган X Y».
    for index, d in enumerate(discoveries[:7], 1):
        tier = next((t for t in TIERS if t.tier == d["tier"]), TIERS[0])
        keyboard.row().add(Text("{} ⛏ {} ур.{} ({};{})".format(index, tier.title, d["tier"], d["x"], d["y"])))
    keyboard.row().add(Text("🔍 Исследовать")).add(Text("Назад"))
    await message.answer("\n".join(lines) if discoveries else "Пока курганы не найдены. Нажми «Исследовать» на карте.", keyboard=keyboard.get_json())
    # Сохраняем кадр карты, из которого открыт список, чтобы «Назад» вернул
    # на тот же участок, а не на домашнюю зону.
    vp = _menu_map_viewport(player)
    await db.set_menu(player["vk_id"], "kurgans:{}:{}".format(*vp) if vp else "kurgans")


def _menu_map_viewport(player):
    """Вернуть (bx0, by0) открытого кадра карты, если он известен из меню."""
    menu = player.get("menu") or ""
    if ":map=" in menu:
        mpart = menu.split(":map=", 1)[1].split(":")
        if len(mpart) == 2 and mpart[0].isdigit() and mpart[1].isdigit():
            return (int(mpart[0]), int(mpart[1]))
    if menu.startswith("map:"):
        parts = menu.split(":")
        if len(parts) == 3 and parts[1].isdigit() and parts[2].isdigit():
            return (int(parts[1]), int(parts[2]))
    return None


async def _back_to_map(message, player, menu, prefix):
    """«Назад» с карточки объекта — вернуть тот же кадр карты, откуда открыли."""
    rest = menu[len(prefix):]
    vp = None
    if ":map=" in rest:
        try:
            _, mpart = rest.split(":map=", 1)
            bx, by = (int(v) for v in mpart.split(":"))
            vp = (bx, by)
        except ValueError:
            vp = None
    if vp:
        await send_map(message, player, vp[0] + 5, vp[1] + 5)
    else:
        await send_map(message, player)
