"""Экран армии, карточка юнита, найм и роспуск."""

import time

import db
from game import tick
from game.buildings import train_bonus
from game.units import UNIT_BY_CODE, UNITS, unit_cost, speed_display
from screens.common import (
    RES_TITLES, city_of, fmt_army, fmt_cost, fmt_duration, kb_army_hub,
    kb_garrisons, kb_hire, kb_hire_menu, ru_name,
)

# Походы, которые ведут рать именно в гарнизон: их показываем в «Гарнизонах»,
# чтобы подмога была видна и в пути, а не только после прибытия.
_GARRISON_MARCH_KINDS = {
    "reinforce": "на подмогу",
    "estate_garrison": "в гарнизон владения",
}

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


def carry_note(u) -> str:
    """Грузоподъёмность рода: сколько ресурсов увозит один воин.

    Лимит добычи в походе — сумма по всей рати (`game.units.army_carry`),
    поэтому обоз решает, сколько уедет: один обозник стоит дюжины пеших.
    Число в карточке — то же, что берёт движок, а не отдельная выдумка.
    """
    return "📦 Грузоподъёмность: {}".format(getattr(u, "capacity", 0))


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


async def garrison_place(player, x, y) -> str:
    """Где стоит гарнизон: город (свой, братчины, союзника) или владение.

    Игрок жаловался, что после «подмоги» братчине рать «пропала»: экран
    Армии показывал только сумму войск вне города, без единой координаты.
    """
    city = await db.get_city_at(int(x), int(y))
    if city:
        if int(city["vk_id"]) == int(player["vk_id"]):
            return "твой город «{}»".format(city["city_name"])
        from screens.attacks import _clan_relation
        rel, cname = await _clan_relation(player, city)
        if rel == "same":
            return "город братчины «{}» — «{}»".format(cname, city["city_name"])
        if rel == "alliance":
            return "город союзника «{}» — «{}»".format(cname, city["city_name"])
        return "чужой город «{}»".format(city["city_name"])
    estate = await db.get_estate_at(int(x), int(y))
    if estate:
        from game.estates import TYPE_BY_CODE
        typ = TYPE_BY_CODE.get(estate.get("type"))
        title = typ.title if typ else "владение"
        if not estate.get("vk_id"):
            return "дикое владение — {}".format(title)
        if int(estate["vk_id"]) == int(player["vk_id"]):
            return "твоё владение — {}".format(title)
        return "владение другого игрока — {}".format(title)
    return "покинутое место (там уже нет ни города, ни владения)"


async def send_army_menu(message, player):
    """Раздел «Армия»: краткая сводка и подменю — Найм, Гарнизоны, Витязи."""
    army = await db.get_army(player["vk_id"])
    levels = await db.get_levels(player["vk_id"])
    learned = await db.get_sciences(player["vk_id"])
    from game.estates import attack_measure
    from game.raids import defense_power
    total = sum(army.values())
    # Атака и оборона — в одной боевой мере (урон + живучесть боевых родов),
    # чтобы числа были сравнимы и не выглядели как перекос защиты.
    lines = [
        "⚔ Армия — {}".format(city_of(player)),
        "⚔ Сила атаки: {} | 🛡 Оборона: {} | 👥 Воинов дома: {}".format(
            attack_measure(army, learned),
            round(defense_power(army, levels.get("chastokol", {}).get("level", 0), learned=learned)),
            total),
    ]
    # Что уже вне города — походы, экспедиции, гарнизоны, осады, караваны.
    # Иначе игрок видит цифры дома и не понимает, почему часть войска
    # «пропала» (например, рать, оставленная гарнизоном).
    busy = await db.get_army_busy(player["vk_id"])
    if busy:
        lines.append("🚩 В походах, экспедициях и гарнизонах: {}".format(
            ", ".join("{} ×{}".format(ru_name(s).capitalize(), n) for s, n in sorted(busy.items()) if n)))
    salary = tick.upkeep_per_hour(army)
    if salary:
        lines.append("💰 Жалование: {}".format(
            ", ".join("{} -{}/ч".format(RES_TITLES[r], round(v, 1)) for r, v in salary.items())))
    lines.append("\nВыбери раздел:")
    await message.answer("\n".join(lines), keyboard=kb_army_hub())
    await db.set_menu(player["vk_id"], "army")


async def send_hire_menu(message, player):
    """Раздел «Найм»: рода войск с числом дома и кнопками найма и роспуска."""
    army = await db.get_army(player["vk_id"])
    now = int(time.time())
    lines = ["⚔ Найм — {}".format(city_of(player))]
    for i, u in enumerate(UNITS, 1):
        count = army.get(u.code, 0)
        if count > 0:
            lines.append("{}. {} ×{}{}".format(i, u.title, count, counter_hint(u.code)))
        else:
            # Ненанятые — одной строкой без счёта; статы и цена живут в карточке юнита.
            lines.append("{}. {}{}".format(i, u.title, counter_hint(u.code)))
    salary = tick.upkeep_per_hour(army)
    if salary:
        lines.append("\n💰 Жалование: {}".format(
            ", ".join("{} -{}/ч".format(RES_TITLES[r], round(v, 1)) for r, v in salary.items())))
    for training in await db.get_trainings(player["vk_id"]):
        lines.append("⏳ Найм: {} ×{} — {}".format(
            ru_name(training["slot"]), training["count"],
            fmt_duration(max(0, training["ready_at"] - now))))
    limit = await training_queue_limit(player["vk_id"])
    lines.append("\n📋 Очереди найма: {}/{} · Коснись рода кнопкой (или цифрой) — откроется карточка с наймом:".format(
        len(await db.get_trainings(player["vk_id"])), limit))
    lines.append("💸 Распустить можно командой: «распустить <род> <число>» — вернёт 20% затрат; "
                 "весь род разом — «распустить все <род>».")
    await message.answer("\n".join(lines), keyboard=kb_hire_menu())
    await db.set_menu(player["vk_id"], "hire")


async def send_garrisons_menu(message, player):
    """Раздел «Гарнизоны»: где стоит рать и идущие подмоги, с отзывом домой."""
    now = int(time.time())
    garrisons = await db.get_own_garrisons(player["vk_id"])
    lines = ["🏠 Гарнизоны и подмоги — {}".format(city_of(player))]
    if garrisons:
        lines.append("\nСтоят гарнизоном:")
        for g in garrisons[:12]:
            place = await garrison_place(player, g["x"], g["y"])
            comp = fmt_army(g.get("army") or {}) or "—"
            lines.append("  • 📍 ({}, {}) — {}\n    {}".format(g["x"], g["y"], place, comp))
        if len(garrisons) > 12:
            lines.append("  … и ещё {} гарнизон(ов).".format(len(garrisons) - 12))
        lines.append("  🏠 Отозвать домой — кнопками ниже.")
        lines.append("     Точечно можно и командой: «вернуть гарнизон X Y»; "
                     "все разом — «вернуть все гарнизоны».")
    else:
        lines.append("\n🔸 Гарнизонов вне города нет.")
    incoming = [m for m in await db.get_marches(player["vk_id"])
                if m.get("kind") in _GARRISON_MARCH_KINDS]
    if incoming:
        lines.append("\nВ пути:")
        for m in incoming:
            place = await garrison_place(player, m["x"], m["y"])
            comp = fmt_army(m.get("army") or {}) or "—"
            lines.append("  • 🚩 {} → ({}, {}) — {}\n    {} · осталось {}".format(
                _GARRISON_MARCH_KINDS[m["kind"]], m["x"], m["y"], place, comp,
                fmt_duration(max(0, int(m["ready_at"]) - now))))
    if not garrisons and not incoming:
        lines.append("Всё войско дома.")
    await message.answer("\n".join(lines), keyboard=kb_garrisons(garrisons))
    await db.set_menu(player["vk_id"], "garrisons")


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
    carry = carry_note(u)
    carry = "\n" + carry if carry else ""
    warning = ""
    if code == "mercenary":
        warning = "\n⚠️ ВНИМАНИЕ: наёмники гибнут в первом ударе целиком — лекари их не спасут. Одноразовое войско!"
    await message.answer("{}\n{}\n{}{}{}{}\nЦена: {}\nЖалование: {}{}{}".format(
        u.title, u.desc, unit_stats_line(u), carry, role, warning, fmt_cost(cost), fmt_cost(u.salary), pocket, matchup), keyboard=kb_hire())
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
        await message.answer("У тебя нет «{}» — распускать нечего.".format(u.title), keyboard=kb_hire_menu())
        await db.set_menu(player["vk_id"], "hire")
        return
    count = max(1, min(have, int(count)))
    await db.add_army(player["vk_id"], code, -count)
    refund = {r: int(v * count * 0.2) for r, v in unit_cost(u, player["nation"]).items()}
    refund = {r: v for r, v in refund.items() if v > 0}
    if refund:
        await db.apply_loot(player["vk_id"], refund)
    await message.answer("💸 Распущено: {} ×{}. Возвращено 20% затрат: {}.".format(
        u.title, count, fmt_cost(refund) if refund else "—"))
    await send_hire_menu(message, player)