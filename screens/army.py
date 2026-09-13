"""Экран армии, карточка юнита, найм и роспуск."""

import time

import db
from game import tick
from game.buildings import train_bonus
from game.units import UNIT_BY_CODE, UNITS, unit_cost, speed_display
from screens.common import (
    RES_TITLES, city_of, fmt_cost, fmt_duration, kb_army, kb_hire, ru_name,
)

_UNIT_NOM = {
    "melee": "пехота", "cavalry": "конница", "ranged": "стрелки",
    "flying": "ловчие птицы", "healer": "целители", "caster": "жрецы",
    "mercenary": "наёмники", "carrier": "обозники",
}


def unit_stats_line(u) -> str:
    """Статы юнита одной строкой: атака · здоровье · защита · скорость."""
    atk = "{}-{}".format(*u.attack) if u.attack else "—"
    return "⚔ Атака: {} · ❤ Здоровье: {} · 🛡 Защита: {} · 👟 Скорость: {}".format(
        atk, u.health, u.defense, speed_display(u))


def counter_matchup(code: str) -> str:
    """Обе стороны таблицы преимуществ юнита: кого бьёт («Сильна против»)
    и кто бьёт его («Уязвима к»). Пустая строка, если отношений нет."""
    from game.battle import COUNTERS
    strong = []
    for dst, mult in COUNTERS.get(code, {}).items():
        strong.append("{} +{}%".format(_UNIT_NOM.get(dst, dst), int(mult * 100)))
    weak = []
    for attacker, targets in COUNTERS.items():
        if attacker != code and code in targets:
            weak.append("{} +{}%".format(_UNIT_NOM.get(attacker, attacker), int(targets[code] * 100)))
    parts = []
    if strong:
        parts.append("⚔ Сильна против: {}".format(", ".join(strong)))
    if weak:
        parts.append("🛡 Уязвима к: {}".format(", ".join(weak)))
    return "\n".join(parts)


def counter_hint(code: str) -> str:
    """Эффективность юнита против других родов: «⚔ против конницы +20%»."""
    from game.battle import COUNTERS
    genitive = {
        "melee": "пехоты", "cavalry": "конницы", "ranged": "стрелков",
        "flying": "ловчих птиц", "healer": "целителей", "caster": "жрецов",
        "mercenary": "наёмников", "carrier": "обозников",
    }
    parts = []
    for dst, mult in COUNTERS.get(code, {}).items():
        parts.append("⚔ против {} +{}%".format(genitive.get(dst, dst), int(mult * 100)))
    return " — " + ", ".join(parts) if parts else ""


async def send_army_menu(message, player):
    army = await db.get_army(player["vk_id"])
    levels = await db.get_levels(player["vk_id"])
    learned = await db.get_sciences(player["vk_id"])
    from game.estates import attack_measure
    from game.raids import defense_power
    total = sum(army.values())
    # Атака и оборона — в одной боевой мере (урон + живучесть боевых родов),
    # чтобы числа в карточке были сравнимы и не выглядели как перекос защиты.
    lines = ["⚔ Армия — {}".format(city_of(player)), "⚔ Сила атаки: {} | 🛡 Оборона: {} | 👥 Воинов: {}".format(attack_measure(army, learned), round(defense_power(army, levels.get("chastokol", {}).get("level", 0), learned=learned)), total)]
    now = int(time.time())
    for i, u in enumerate(UNITS, 1):
        count = army.get(u.code, 0)
        if count > 0:
            lines.append("{}. {} ×{}{}".format(i, u.title, count, counter_hint(u.code)))
        else:
            # Ненанятые — одной строкой без счёта; статы и цена живут в карточке юнита.
            lines.append("{}. {}{}".format(i, u.title, counter_hint(u.code)))
    # Легенда шкалы скорости: пеший ход = 10, быстрее = больше.
    lines.append("\n👟 Скорость хода (пеший = 10): птицы 20 · конница 17 · наёмники 11 · "
                 "пехота/стрелки/целители/жрецы 10 · обозники 8. Поход идёт по среднему составу: "
                 "быстрые роды тянут вперёд, обоз придерживает.")
    # Что уже вне города — походы, экспедиции, гарнизоны, осады, караваны.
    # Иначе игрок видит цифры дома и не понимает, почему часть войска
    # «пропала» (например, рать, оставленная гарнизоном владения).
    busy = await db.get_army_busy(player["vk_id"])
    if busy:
        lines.append("\n🚩 В походах, экспедициях и гарнизонах: {}".format(
            ", ".join("{} ×{}".format(ru_name(s).capitalize(), n) for s, n in sorted(busy.items()) if n)))
    salary = tick.upkeep_per_hour(army)
    if salary:
        lines.append("\n💰 Жалование: {}".format(", ".join("{} -{}/ч".format(RES_TITLES[r], round(v, 1)) for r, v in salary.items())))
    for training in await db.get_trainings(player["vk_id"]):
        lines.append("⏳ Найм: {} ×{} — {}".format(ru_name(training["slot"]), training["count"], fmt_duration(max(0, training["ready_at"] - now))))
    limit = await training_queue_limit(player["vk_id"])
    lines.append("\n📋 Очереди найма: {}/{} · Выбери юнит цифрой для подробностей и найма:".format(len(await db.get_trainings(player["vk_id"])), limit))
    lines.append("💸 «Распустить <род>» — вернуть 20% затрат на войско.")
    has_troops = [u.code for u in UNITS if army.get(u.code, 0) > 0]
    await message.answer("\n".join(lines), keyboard=kb_army(has_troops))
    await db.set_menu(player["vk_id"], "army")


async def send_unit_card(message, player, code):
    u = UNIT_BY_CODE.get(code)
    if not u:
        await message.answer("Не знаю такого войска.")
        return
    cost = unit_cost(u, player["nation"])
    # Сколько войск этого рода потянет текущая казна (по узкому ресурсу).
    affordable = None
    for res, amount in cost.items():
        can = int(player.get(res, 0)) // amount if amount else 10 ** 9
        affordable = can if affordable is None else min(affordable, can)
    affordable = affordable or 0
    if affordable >= 1:
        pocket = "\n💰 Казна позволяет нанять ещё: {}".format(affordable)
    else:
        pocket = "\n💰 В казне не хватает даже на одного."
    matchup = counter_matchup(code)
    if matchup:
        matchup = "\n" + matchup
    role = "\n" + u.role if u.role else ""
    warning = ""
    if code == "mercenary":
        warning = "\n⚠️ ВНИМАНИЕ: наёмники гибнут в первом ударе целиком — лекари их не спасут. Одноразовое войско!"
    await message.answer("{}\n{}\n{}{}{}\nЦена: {}\nЖалование: {}{}{}".format(
        u.title, u.desc, unit_stats_line(u), role, warning, fmt_cost(cost), fmt_cost(u.salary), pocket, matchup), keyboard=kb_hire())
    await db.set_menu(player["vk_id"], "unit:{}".format(code))


async def training_queue_limit(vk_id: int) -> int:
    """Число одновременных очередей найма: 1 + уровень «Войсковой выучки»."""
    learned = await db.get_sciences(vk_id)
    return 1 + sum(1 for c in learned if c.startswith("voysko"))


async def try_hire(message, player, u, count):
    levels = await db.get_levels(player["vk_id"])
    req = levels.get(u.req_building, {}).get("level", 0)
    if req < u.req_level:
        from game.buildings import BUILDING_BY_CODE
        b = BUILDING_BY_CODE.get(u.req_building)
        await message.answer("Нужно здание «{}» ур. {}.".format(b.title if b else u.req_building, u.req_level))
        return
    limit = await training_queue_limit(player["vk_id"])
    active = await db.count_active_trainings(player["vk_id"])
    if active >= limit:
        await message.answer("Все очереди найма заняты ({} из {}). Изучи «Войсковую выучку», чтобы открыть ещё.".format(active, limit))
        return
    # Ограничение найма — только казной: можно нанять столько, на сколько хватит
    # ресурсов. Верхний предохранитель лишь от опечаток вроде «нанять 999999999».
    count = max(1, min(10 ** 4, int(count)))
    costs = {k: v * count for k, v in unit_cost(u, player["nation"]).items()}
    if not await db.spend_resources(player["vk_id"], costs):
        have = {r: int(player.get(r, 0) or 0) for r in costs}
        deficit = {r: v - have.get(r, 0) for r, v in costs.items() if v > have.get(r, 0)}
        await message.answer("Не хватает ресурсов: {}.".format(fmt_cost(deficit)))
        return
    speed = train_bonus(levels, u.code)
    ready_at = int(time.time()) + max(1, int(u.train_sec * count * speed))
    await db.start_training(player["vk_id"], u.code, count, ready_at)
    await message.answer("⚔ Найм начат: {} ×{}. Готово через {}.".format(u.title, count, fmt_duration(max(1, ready_at - int(time.time())))))
    from screens.quests import _check_quests
    await _check_quests(message, player)


async def try_dismiss(message, player, code, count):
    """Роспуск войска: снимает воинов со счёта и возвращает 20% затрат на найм."""
    u = UNIT_BY_CODE.get(code)
    if not u:
        await message.answer("Не знаю такого войска.")
        return
    army = await db.get_army(player["vk_id"])
    have = army.get(code, 0)
    if have <= 0:
        await message.answer("У тебя нет «{}» — распускать нечего.".format(u.title), keyboard=kb_army([]))
        await db.set_menu(player["vk_id"], "army")
        return
    count = max(1, min(have, int(count)))
    await db.add_army(player["vk_id"], code, -count)
    refund = {r: int(v * count * 0.2) for r, v in unit_cost(u, player["nation"]).items()}
    refund = {r: v for r, v in refund.items() if v > 0}
    if refund:
        await db.apply_loot(player["vk_id"], refund)
    await message.answer("💸 Распущено: {} ×{}. Возвращено 20% затрат: {}.".format(
        u.title, count, fmt_cost(refund) if refund else "—"))
    await send_army_menu(message, player)