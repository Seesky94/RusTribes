"""Экраны строительства и действия с постройками."""

import time

from vkbottle import Keyboard, Text

import config
import db
from game.buildings import (
    BUILDING_BY_CODE, CATEGORIES, cost_for, build_time_sec, building_output,
    city_storage_cap, trade_pop_mult, extra_bonus_text,
    new_level_text, bonus_parts,
)
from game import decrees, tick
from game.textfmt import headed, num, silver as silver_text
from screens.common import (
    RES_TITLES, _as_dict, city_of, fmt_cost, fmt_duration, kb_main, kb_main_for,
    kb_numbers,
)


def kb_build_categories():
    kb = Keyboard()
    for i, (code, data) in enumerate(CATEGORIES.items(), 1):
        if (i - 1) % 2 == 0:
            kb.row()
        kb.add(Text("{} {}".format(i, data["title"])))
    kb.row().add(Text("🏠 Главная")).add(Text("Назад"))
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
    learned = await db.get_sciences(player["vk_id"])
    # player приходит и словарём, и строкой из базы — берём одно и то же.
    population = tick.population(levels, _as_dict(player).get("population_debt", 0) or 0)
    text = ["{} {}".format(b.emoji, b.title), b.desc, "Уровень: {}/{}".format(lvl, b.max_level)]
    text.append(building_parameter_text(b, lvl, player["nation"], levels=levels,
                                        learned=learned, population=population))
    if target > lvl:
        # При улучшении печатаем только то, что меняется: полный список
        # усилений уже стоит выше, а два одинаковых столбика подряд читались
        # как шум («оборона +21%» и рядом «оборона +24%»).
        text.append(building_parameter_text(
            b, target, player["nation"], head="📈 При улучшении", levels=levels,
            learned=learned, population=population, was_level=lvl))
        new_at_level = new_level_text(b, target)
        if new_at_level:
            text.append("🎁 Новое — {}".format(new_at_level))
    if target > lvl:
        text.append("\n📈 Улучшение: {} → {}".format(lvl, target))
        text.append("Стоимость: {}".format(fmt_cost(cost_for(b, target))))
        # «Указ о стройке» сокращает срок — и карточка обещает ровно тот срок,
        # который потом запишет `try_build`.
        text.append("Время: {}".format(fmt_duration(
            await build_seconds(player, b, target))))
    # Стройка уже идёт — её можно докинуть за серебро: час работы за знак.
    ready_at = (levels.get(code) or {}).get("ready_at")
    speed_cost = 0
    if ready_at:
        from game.scrolls import speedup_cost
        speed_cost = speedup_cost(int(ready_at) - int(time.time()))
        text.append("⚡ Досрочно: {}.".format(
            silver_text(speed_cost)))
    keyboard = Keyboard().row()
    if target > lvl:
        keyboard.add(Text("🏗 Улучшить {}".format(b.title)))
    if speed_cost:
        keyboard.row().add(Text("⚡ Достроить {}".format(b.title)))
    keyboard.row().add(Text("🏠 Главная")).add(Text("Назад"))
    await message.answer("\n".join(text), keyboard=keyboard.get_json())
    await db.set_menu(player["vk_id"], "building:{}:cat={}".format(code, cat) if cat else "building:{}".format(code))


async def handle_speedup_building(message, player, b):
    """Досрочная достройка за серебро: час работы — один знак.

    Принимает и здание, и его код: роутер разбирает кнопку по названию
    (`BUILDING_BY_TITLE` отдаёт здание), а команда «достроить <здание>» — тем же путём.
    """
    from game.scrolls import speedup_cost
    b = BUILDING_BY_CODE.get(b) if isinstance(b, str) else b
    if not b:
        await message.answer("Нет такого здания.")
        return
    code = b.code
    levels = await db.get_levels(player["vk_id"])
    ready_at = (levels.get(code) or {}).get("ready_at")
    if not ready_at:
        await message.answer("Эта стройка уже не идёт.")
        return
    cost = speedup_cost(int(ready_at) - int(time.time()))
    if int(_as_dict(player).get("silver") or 0) < cost:
        await message.answer("Нужно {}.".format(silver_text(cost)))
        return
    if not await db.spend_resources(player["vk_id"], {"silver": cost}, kind="build",
                                    note="досрочная стройка «{}»".format(b.title)):
        await message.answer("Не удалось списать серебро.")
        return
    await db.speed_up_construction(player["vk_id"], b.code)
    await db.finish_constructions(player["vk_id"], int(time.time()))
    await message.answer("⚡ Досрочно достроено: {} — {}.".format(
        b.title, silver_text(cost)), keyboard=await kb_main_for(player))


def building_parts(b, level, nation, levels=None, learned=None, population=0):
    """Пункты «что даёт здание» — без заголовка.

    None — у здания нет ни добычи, ни усилений, о чём стоило бы говорить.
    Всё в одном месте: и добывающие здания (Стена и Двор волхвов отдают
    усиления списком), и те, чьи числа зависят от города в целом — вместимость
    амбаров растёт от науки «Житница», выручка Торговых рядов — от населения.
    """
    if level <= 0:
        return None
    if b.prod_resource == "storage":
        return ["вместимость амбаров {}".format(city_storage_cap(levels or {}, learned))]
    if b.prod_resource == "people":
        per_house = BUILDING_BY_CODE["izby"].prod_per_level
        return (["население +{}".format(level * per_house),
                 "еды +{}/ч".format(num(level * per_house * config.POP_FOOD_PER_HOUR))]
                + (extra_bonus_text(b, level) or []))
    if b.code == "gorodishe":
        return ["наука +{}/ч".format(num(level * config.SCIENCE_GORODISHE_BASE)),
                "дань в казну +{}/ч".format(num(level * config.TAX_GORODISHE_FLAT)),
                "мест под жителей +{}".format(
                    level * config.POPULATION_GORODISHE_BONUS)]
    parts = bonus_parts(b, level)
    if parts is not None:
        return list(parts)
    lines = []
    if b.prod_resource:
        label = RES_TITLES.get(b.prod_resource, b.prod_resource)
        tail = ""
        if b.code == "torgovye_ryady" and population:
            # Показываем, во сколько раз торг разбогател от жителей города.
            tail = ", с надбавкой за жителей ×{}".format(round(trade_pop_mult(population), 2))
        lines.append("{} +{}/ч{}".format(
            label, num(building_output(b, level, nation, population)), tail))
    lines += extra_bonus_text(b, level) or []
    return lines or None


def building_parameter_text(b, level, nation, head="Параметр", levels=None,
                            learned=None, population=0, was_level=None):
    """Что здание даёт городу: короткое — одной строкой, длинное — столбиком.

    У зданий с несколькими усилениями (Стена, Двор волхвов) перечень идёт
    по пункту на строку: одной строкой он уезжал далеко вправо и читался
    в лучшем случае наполовину. head меняется там, где строку зовут не
    «параметром», а «при улучшении»: тогда печатается только то, что
    меняется от was_level — полный список уже стоит выше.
    """
    if level <= 0:
        return "{}: не построено".format(head)
    parts = building_parts(b, level, nation, levels, learned, population)
    if was_level is not None:
        before = building_parts(b, was_level, nation, levels, learned, population) or []
        parts = [p for p in (parts or []) if p not in before]
        if not parts:
            return "{}: без перемен".format(head)
    elif not parts:
        return "{}: уровень {}".format(head, level)
    if len(parts) == 1:
        return "{}: {}".format(head, parts[0])
    return headed("{}:".format(head), parts)


async def send_buildings_list(message, player):
    levels = await db.get_levels(player["vk_id"])
    learned = await db.get_sciences(player["vk_id"])
    population = tick.population(levels, _as_dict(player).get("population_debt", 0) or 0)
    lines = ["🏛 Здания — {}".format(city_of(player))]
    for code, data in sorted(levels.items(), key=lambda item: item[1].get("level", 0)):
        if data.get("level", 0) > 0:
            b = BUILDING_BY_CODE.get(code)
            if b:
                lines.append("{} {} — ур. {}\n{}".format(
                    b.emoji, b.title, data["level"],
                    building_parameter_text(b, data["level"], player["nation"],
                                            levels=levels, learned=learned,
                                            population=population)))
    await message.answer("\n".join(lines) if len(lines) > 1 else "Пока ничего не построено.", keyboard=await kb_main_for(player))


async def build_seconds(player, b, target: int) -> int:
    """Срок стройки с указом: одно место счёта для карточки и записи.

    Карточка обещает срок, `try_build` записывает его же: если бы они считали
    по-разному, игрок читал «Готово через 2 ч» и ждал четыре.
    """
    mult = decrees.build_mult(await decrees.active(player["vk_id"]))
    return max(1, int(round(build_time_sec(b, target) * mult)))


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
        await message.answer("⏳ {}: уже идёт стройка до ур. {}.".format(b.title, current))
        return
    build_sec = await build_seconds(player, b, target)
    ready_at = int(time.time()) + build_sec
    # Стройка берётся заявкой ДО списания: второе нажатие не оплатит её дважды
    # и не сдвинет срок первой.
    if not await db.start_construction(player["vk_id"], b.code, target, ready_at):
        await message.answer("⏳ {}: стройка уже идёт.".format(b.title))
        return
    costs = cost_for(b, target)
    if not await db.spend_resources(player["vk_id"], costs, kind="build",
                                    note="стройка «{}» до ур. {}".format(b.title, target)):
        await db.release_construction(player["vk_id"], b.code)
        await message.answer("Не хватает: {}.".format(fmt_cost(_deficit(player, costs))))
        return
    await message.answer("🏗 {}: стройка до ур. {}. Готово через {}.".format(
        b.title, target, fmt_duration(build_sec)))