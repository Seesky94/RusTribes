"""Экраны строительства и действия с постройками."""

import time

from vkbottle import Keyboard, Text

import config
import db
from game.buildings import (
    BUILDING_BY_CODE, CATEGORIES, cost_for, build_time_sec, prod_for,
    storage_cap, extra_bonus_text, new_level_text, bonus_parts,
)
from game.textfmt import headed
from screens.common import (
    RES_TITLES, city_of, fmt_cost, fmt_duration, kb_main, kb_numbers,
)


def kb_build_categories():
    kb = Keyboard()
    for i, (code, data) in enumerate(CATEGORIES.items(), 1):
        if (i - 1) % 2 == 0:
            kb.row()
        kb.add(Text("{} {}".format(i, data["title"])))
    kb.row().add(Text("Назад"))
    return kb.get_json()


async def send_construction_categories(message, player):
    lines = ["🏗 Строительство — выбери раздел:"]
    levels = await db.get_levels(player["vk_id"])
    for i, (code, data) in enumerate(CATEGORIES.items(), 1):
        built = sum(1 for c in data.get("codes", []) if levels.get(c, {}).get("level", 0) > 0)
        lines.append("{}. {} (построено {}/{})".format(i, data["title"], built, len(data.get("codes", []))))
    await message.answer("\n".join(lines), keyboard=kb_build_categories())
    await db.set_menu(player["vk_id"], "build")


async def send_build_category(message, player, cat):
    data = CATEGORIES.get(cat)
    if not data:
        await message.answer("Нет такого раздела.")
        return
    levels = await db.get_levels(player["vk_id"])
    lines = ["🏗 {} — выбери здание:".format(data["title"])]
    for i, code in enumerate(data.get("codes", []), 1):
        b = BUILDING_BY_CODE[code]
        lvl = levels.get(code, {}).get("level", 0)
        lines.append("{}. {} — ур. {}/{}".format(i, b.emoji + " " + b.title, lvl, b.max_level))
    kb = kb_numbers(len(data.get("codes", [])))
    await message.answer("\n".join(lines), keyboard=kb)
    await db.set_menu(player["vk_id"], "constr_cat:{}:{}".format(cat, len(data.get("codes", []))))


async def send_building_detail(message, player, code, cat=None):
    b = BUILDING_BY_CODE.get(code)
    if not b:
        await message.answer("Нет такого здания.")
        return
    levels = await db.get_levels(player["vk_id"])
    lvl = levels.get(code, {}).get("level", 0)
    target = min(b.max_level, lvl + 1)
    if cat is None:
        cat = next((c for c, data in CATEGORIES.items() if code in data.get("codes", [])), "")
    text = ["{} {}".format(b.emoji, b.title), b.desc, "Уровень: {}/{}".format(lvl, b.max_level)]
    text.append(building_parameter_text(b, lvl, player["nation"]))
    if target > lvl:
        text.append(building_parameter_text(b, target, player["nation"],
                                            head="📈 При улучшении"))
        new_at_level = new_level_text(b, target)
        if new_at_level:
            text.append("🎁 Новое: {}".format(new_at_level))
    if target > lvl:
        text.append("\n📈 Улучшение: {} → {}".format(lvl, target))
        text.append("Стоимость: {}".format(fmt_cost(cost_for(b, target))))
        text.append("Время: {}".format(fmt_duration(build_time_sec(b, target))))
    keyboard = Keyboard().row()
    if target > lvl:
        keyboard.add(Text("🏗 Улучшить {}".format(b.title)))
    keyboard.row().add(Text("Назад"))
    await message.answer("\n".join(text), keyboard=keyboard.get_json())
    await db.set_menu(player["vk_id"], "building:{}:cat={}".format(code, cat) if cat else "building:{}".format(code))


def building_parameter_text(b, level, nation, head="Параметр"):
    """Что здание даёт городу: короткое — одной строкой, длинное — столбиком.

    У зданий с несколькими усилениями (Стена, Двор волхвов) перечень идёт
    по пункту на строку: одной строкой он уезжал далеко вправо и читался
    в лучшем случае наполовину. head меняется там, где строку зовут не
    «параметром», а «при улучшении».
    """
    if level <= 0:
        return "{}: не построено".format(head)
    if b.prod_resource == "storage":
        return "{}: вместимость амбаров {}".format(head, storage_cap(level))
    if b.prod_resource == "people":
        per_house = BUILDING_BY_CODE["izby"].prod_per_level
        return "{}: население +{} (выращивает до {} еды/ч)".format(
            head, level * per_house, round(level * per_house * config.POP_FOOD_PER_HOUR, 1))
    if b.code == "gorodishe":
        return "{}: наука +{}/ч · дань +{}/ч".format(
            head, round(level * config.SCIENCE_GORODISHE_BASE, 1),
            round(level * config.TAX_GORODISHE_FLAT, 1))
    # Стена и Двор волхвов отдают усиления списком — столбиком и печатаем.
    parts = bonus_parts(b, level)
    if parts is not None:
        return headed("{}:".format(head), parts)
    if b.prod_resource:
        return "{}: {} +{}/ч".format(head, RES_TITLES.get(b.prod_resource, b.prod_resource), round(prod_for(b, level, nation), 1))
    bonus = extra_bonus_text(b, level)
    if bonus:
        return "{}: {}".format(head, bonus)
    return "{}: уровень {}".format(head, level)


async def send_buildings_list(message, player):
    levels = await db.get_levels(player["vk_id"])
    lines = ["🏛 Здания — {}".format(city_of(player))]
    for code, data in sorted(levels.items(), key=lambda item: item[1].get("level", 0)):
        if data.get("level", 0) > 0:
            b = BUILDING_BY_CODE.get(code)
            if b:
                lines.append("{} {} — ур. {}\n{}".format(b.emoji, b.title, data["level"], building_parameter_text(b, data["level"], player["nation"])))
    await message.answer("\n".join(lines) if len(lines) > 1 else "Пока ничего не построено. Открой «Строительство».", keyboard=kb_main())


def _deficit(player, costs: dict) -> dict:
    """Чего не хватает на стройку: только превышение над казной игрока."""
    have = {r: int(player.get(r, 0) or 0) for r in costs}
    return {r: v - have.get(r, 0) for r, v in costs.items() if v > have.get(r, 0)}


async def try_build(message, player, b):
    levels = await db.get_levels(player["vk_id"])
    cur = levels.get(b.code, {}).get("level", 0)
    target = cur + 1
    if target > b.max_level:
        await message.answer("{} уже на максимальном уровне {}.".format(b.title, b.max_level))
        return
    current = levels.get(b.code, {}).get("target_level")
    if current:
        await message.answer("⏳ {} уже строится до ур. {}.".format(b.title, current))
        return
    costs = cost_for(b, target)
    if not await db.spend_resources(player["vk_id"], costs):
        await message.answer("Не хватает ресурсов: {}.".format(fmt_cost(_deficit(player, costs))))
        return
    ready_at = int(time.time()) + build_time_sec(b, target)
    await db.start_construction(player["vk_id"], b.code, target, ready_at)
    await message.answer("🏗 {} строится до ур. {}. Готово через {}.".format(b.title, target, fmt_duration(build_time_sec(b, target))))