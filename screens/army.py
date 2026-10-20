"""Экран армии, карточка юнита, найм и роспуск."""

import time

import db
from game import tick
from game.balance import COMBAT_SLOTS
from game.buildings import train_bonus
from game.messaging import overflow_line
from game.textfmt import headed
from game.units import UNIT_BY_CODE, UNITS, unit_cost, speed_display
from screens.common import (
    RES_TITLES, army_lines, city_of, fmt_army, fmt_cost, fmt_duration,
    kb_army_hub, kb_garrisons, kb_hire, kb_hire_menu, ru_name,
)

# Походы, которые ведут рать именно в гарнизон: их показываем в «Гарнизонах»,
# чтобы подмога была видна и в пути, а не только после прибытия.
_GARRISON_MARCH_KINDS = {
    "reinforce": "на подмогу",
    "estate_garrison": "в гарнизон владения",
}

def unit_stats_lines(u) -> list:
    """Статы рода — по строке на стат: атака, здоровье, защита, скорость.

    Одной строкой через « · » они уезжали вправо; в карточке обозника к ним
    добавляются груз и умение, и с телефона это читалось как каша.
    """
    atk = "{}-{}".format(*u.attack) if u.attack else "—"
    return [
        "⚔ Атака: {}".format(atk),
        "❤ Здоровье: {}".format(u.health),
        "🛡 Защита: {}".format(u.defense),
        "👟 Скорость: {}".format(speed_display(u)),
    ]


def carry_note(u) -> str:
    """Грузоподъёмность рода: сколько ресурсов увозит один воин.

    Лимит добычи в походе — сумма по всей рати (`game.units.army_carry`),
    поэтому обоз решает, сколько уедет: один обозник стоит дюжины пеших.
    Число в карточке — то же, что берёт движок, а не отдельная выдумка.
    """
    return "📦 Грузоподъёмность: {}".format(getattr(u, "capacity", 0))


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
    keep = await db.get_keep_at(int(x), int(y))
    if keep:
        # Крепость братчины держат те же гарнизоны, что и город: она воюет и
        # принимает подмогу (game/keep_war).
        from screens.attacks import keep_relation
        rel = await keep_relation(player, keep)
        name = keep.get("clan_name") or "без имени"
        if rel == "mine":
            return "крепость братчины «{}» — «{}»".format(name, keep["name"])
        if rel == "alliance":
            return "крепость союзника «{}» — «{}»".format(name, keep["name"])
        return "чужая крепость «{}»".format(keep["name"])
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
    return "покинутое место"


def home_units(army: dict, combat: bool = True) -> list:
    """Состав войска по родам — как в «Найме», только ненулевые.

    Списком, а не строкой через запятую: в сводке эти рода идут столбиком,
    по строке на род, — иначе строка про город уезжает далеко вправо и в
    мессенджере рвётся сама по себе.
    """
    codes = [u.code for u in UNITS if (u.code in COMBAT_SLOTS) == combat]
    return ["{} ×{}".format(UNIT_BY_CODE[c].title, army[c])
            for c in codes if army.get(c)]


def salary_lines(army: dict, learned=None, outside: dict | None = None) -> list:
    """Жалование рати — по строке на ресурс (с наукой «Урочное дело»).

    Дома рать стоит полного жалования, а в походе и гарнизоне — половины
    (`game.tick.outside_upkeep_per_hour`), поэтому экран называет тот же расход,
    что уходит из казны, а не одну половину правды.
    """
    salary = dict(tick.upkeep_per_hour(army, learned) or {})
    if outside:
        for r, v in tick.outside_upkeep_per_hour(outside, learned).items():
            salary[r] = round(salary.get(r, 0) + v, 2)
    return ["{} -{}/ч".format(RES_TITLES[r], round(v, 1)) for r, v in salary.items()]


def training_lines(trainings: list) -> list:
    """Очередь найма — по строке на очередь, с остатком времени."""
    now = int(time.time())
    return ["{} ×{} — {}".format(ru_name(t["slot"]).capitalize(), t["count"],
                                 fmt_duration(max(0, t["ready_at"] - now)))
            for t in trainings]


async def help_lines(player) -> list:
    """Подмога у города: чужие гарнизоны — стоящие и идущие.

    Оборону города держат вместе с чужими гарнизонами (`resolve_march`
    собирает обороняющиеся контингенты из `garrisons`), поэтому игроку важно
    видеть не только своё войско: без этих строк присланная подмога для него
    не видна, как раньше не видна была своя отправленная (см. «Гарнизоны»).
    """
    x, y = player.get("map_x"), player.get("map_y")
    if x is None or y is None:
        return []
    me = int(player["vk_id"])

    def fold(bucket: dict, owner: int, army: dict) -> None:
        if owner == me or not army:
            return
        army_map = bucket.setdefault(owner, {})
        for code, count in army.items():
            if count:
                army_map[code] = army_map.get(code, 0) + count

    standing, coming, coming_eta = {}, {}, {}
    for g in await db.get_garrisons_at(int(x), int(y)):
        fold(standing, int(g.get("owner_vk_id") or 0), g.get("army") or {})
    now = int(time.time())
    for march in await db.get_all_marches():
        if march.get("kind") != "reinforce":
            continue
        if (int(march["x"]), int(march["y"])) != (int(x), int(y)):
            continue
        owner = int(march["vk_id"])
        fold(coming, owner, march.get("army") or {})
        eta = int(march.get("ready_at") or 0)
        if eta and (owner not in coming_eta or eta < coming_eta[owner]):
            coming_eta[owner] = eta

    lines = []
    for owner, army in sorted(standing.items()):
        who = await db.get_player(owner)
        lines.append(headed("🛡 Подмога от «{}»:".format(
            who["name"] if who else "Кто-то"), army_lines(army) or ["—"]))
    for owner, army in sorted(coming.items()):
        who = await db.get_player(owner)
        eta = coming_eta.get(owner) or 0
        left = ("прибудет через {}".format(fmt_duration(max(0, eta - now)))
                if eta else "срок неизвестен")
        lines.append(headed("🛡 Идёт подмога от «{}»:".format(
            who["name"] if who else "Кто-то"), army_lines(army) or ["—"]))
        lines.append("   " + left)
    return lines


async def send_army_menu(message, player):
    """Раздел «Армия»: краткая сводка и подменю — Найм, Гарнизоны, Витязи."""
    army = await db.get_army(player["vk_id"])
    from game.raids import city_attack, city_defense
    total = sum(army.values())
    # Атака и оборона — в одной боевой мере (урон + живучесть боевых родов),
    # чтобы числа были сравнимы и не выглядели как перекос защиты.
    # Оба числа — тем же расчётом, что и бой: удар — с науками, реликвиями,
    # знаменем, волхвами, витязями и жрецами (`city_attack`), оборона — ещё и
    # со стенами и чужой подмогой (`city_defense`). Раньше здесь стояло голое
    # войско без снаряжения, и оба числа расходились с настоящим боем.
    attack = await city_attack(player["vk_id"])
    city = await city_defense(player["vk_id"], player.get("map_x"), player.get("map_y"))
    defense_note = " (с подмогой)" if city["help_warriors"] else ""
    # Сводка — столбиком, по числу на строку: одной строкой числа уезжали
    # вправо, и в мессенджере их приходилось собирать из переносов.
    lines = [
        "⚔ Армия — {}".format(city_of(player)),
        "⚔ Сила атаки: {}".format(attack["power"]),
        "🛡 Оборона: {}{}".format(city["power"], defense_note),
        "👥 Воинов дома: {}".format(total),
    ]
    # Кто именно стоит в городе: без этого видна лишь сумма, и игрок не понимает,
    # что у него в строю, а что в обозе.
    lines.append(headed("🏠 В городе:",
                        home_units(army) or ["боевого войска нет"]))
    support = home_units(army, combat=False)
    if support:
        lines.append(headed("🎒 Обоз и тыл:", support))
    # Очередь найма: игрок должен видеть, что нанимается, и не ждать вслепую
    # конца очереди, как раньше — видеть это можно было только в «Найме».
    trainings = await db.get_trainings(player["vk_id"])
    if trainings:
        lines.append(headed("⏳ Найм:", training_lines(trainings)))
    # И чужая подмога — она тоже держит оборону, но в своём войске не числится.
    lines.extend(await help_lines(player))
    # Что уже вне города — походы, экспедиции, гарнизоны, караваны.
    # Иначе игрок видит цифры дома и не понимает, почему часть войска
    # «пропала» (например, рать, оставленная гарнизоном).
    busy = await db.get_army_busy(player["vk_id"])
    if busy:
        lines.append(headed("🚩 В походах, экспедициях и гарнизонах:",
                            ["{} ×{}".format(ru_name(s).capitalize(), n)
                             for s, n in sorted(busy.items()) if n]))
    # Рати в пути: куда идут и когда придут. Без этого в сводке была только
    # сумма войск вне города, и идущий поход было не отличить от гарнизона.
    now = int(time.time())
    # Обоз каравана идёт своим ходом и ратью не считается — его путь виден
    # в караванных делах, а не в сводке войска.
    on_road = [m for m in await db.get_marches(player["vk_id"])
               if int(m.get("ready_at") or 0) > now
               and m.get("kind") != "caravan_return"]
    if on_road:
        from game.military import march_type as _mt
        rows = []
        for m in on_road:
            left = fmt_duration(max(0, int(m["ready_at"]) - now))
            x, y = m.get("x", "?"), m.get("y", "?")
            if m.get("kind") == "return":
                head = "🏠 Возвращение из похода ({}, {}) — домой через {}".format(x, y, left)
            else:
                head = "{} ({}, {}) — придёт через {}".format(
                    _mt(m.get("kind")).title, x, y, left)
            rows.append("{}\n     {}".format(head, fmt_army(m.get("army") or {}) or "—"))
        lines.append(headed("🚩 Рати в пути:", rows))
    # Верность рати — мера недоплаты жалования: она тает, покуда казна не
    # платит, и ниже безопасной черты рать начинает расходиться. Стоит перед
    # жалованием: сперва мера, потом расход, который её и двигает.
    from game import loyalty as _loyal
    units = sum(army.values()) + sum(busy.values())
    if units:
        lines.append(headed("🤝 Верность рати:", _loyal.army_loyalty_lines(
            _loyal.from_player(player), units)))
    salary = salary_lines(army, await db.get_sciences(player["vk_id"]), outside=busy)
    if salary:
        lines.append(headed("💰 Жалование:", salary))
    lines.append("\nВыбери раздел:")
    await message.answer("\n".join(lines), keyboard=kb_army_hub())
    await db.set_menu(player["vk_id"], "army")


async def send_hire_menu(message, player):
    """Раздел «Найм»: рода войск с числом дома и кнопками найма и роспуска."""
    army = await db.get_army(player["vk_id"])
    lines = ["⚔ Найм — {}".format(city_of(player))]
    for i, u in enumerate(UNITS, 1):
        count = army.get(u.code, 0)
        if count > 0:
            lines.append("{}. {} ×{}".format(i, u.title, count))
        else:
            # Ненанятые — одной строкой без счёта; статы, цена и преимущества
            # против родов живут в карточке юнита (тап по строке).
            lines.append("{}. {}".format(i, u.title))
    salary = salary_lines(army, await db.get_sciences(player["vk_id"]),
                          outside=await db.get_army_busy(player["vk_id"]))
    if salary:
        lines.append("\n" + headed("💰 Жалование:", salary))
    trainings = await db.get_trainings(player["vk_id"])
    if trainings:
        lines.append(headed("⏳ Найм:", training_lines(trainings)))
    limit = await training_queue_limit(player["vk_id"])
    lines.extend([
        "",
        "📋 Очереди найма: {} из {}".format(len(trainings), limit),
        "💸 Роспуск — «распустить <род> <число>» или «распустить все <род>». "
        "Вернётся 20% затрат.",
    ])
    # Найм ждут своим ходом: серебра в ускорении нет, оно уходит в походы и владения.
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
        # Командой отзывают один гарнизон — на большее числа кнопок в игре нет.
        lines.append("  🏠 По одному — «вернуть гарнизон X Y».")
    else:
        lines.append("\n🔸 Гарнизонов вне города нет.")
    incoming = [m for m in await db.get_marches(player["vk_id"])
                if m.get("kind") in _GARRISON_MARCH_KINDS]
    if incoming:
        lines.append("\nВ пути:")
        for m in incoming:
            place = await garrison_place(player, m["x"], m["y"])
            comp = fmt_army(m.get("army") or {}) or "—"
            lines.append("  • 🚩 {} → ({}, {}) — {}".format(
                _GARRISON_MARCH_KINDS[m["kind"]], m["x"], m["y"], place))
            lines.append("     {}".format(comp))
            lines.append("     осталось {}".format(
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
        pocket = "💰 Казна позволяет нанять ещё: {}".format(affordable)
    else:
        pocket = "💰 В казне не хватает даже на одного."
    # Карточка рода — по строке на всё: статы, груз, умение, цена, жалование.
    lines = [u.title, u.desc]
    lines.extend(unit_stats_lines(u))
    if carry_note(u):
        lines.append(carry_note(u))
    if u.role:
        lines.append(u.role)
    lines.append("Цена: {}".format(fmt_cost(cost)))
    lines.append("Жалование: {}".format(fmt_cost(u.salary)))
    if pocket:
        lines.append(pocket)
    await message.answer("\n".join(lines), keyboard=kb_hire())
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
        await message.answer("Все очереди найма заняты ({} из {}). Больше откроет «Войсковая выучка».".format(active, limit))
        return
    # Ограничение найма — только казной: можно нанять столько, на сколько хватит
    # ресурсов. Верхний предохранитель лишь от опечаток вроде «нанять 999999999».
    count = max(1, min(10 ** 4, int(count)))
    costs = {k: v * count for k, v in unit_cost(u, player["nation"]).items()}
    if not await db.spend_resources(player["vk_id"], costs, kind="hire",
                                    note="найм {} ×{}".format(u.title, count)):
        have = {r: int(player.get(r, 0) or 0) for r in costs}
        deficit = {r: v - have.get(r, 0) for r, v in costs.items() if v > have.get(r, 0)}
        await message.answer("Не хватает ресурсов: {}.".format(fmt_cost(deficit)))
        return
    speed = train_bonus(levels, u.code)
    ready_at = int(time.time()) + max(1, int(u.train_sec * count * speed))
    if not await db.start_training(player["vk_id"], u.code, count, ready_at, limit=limit):
        # Очередь заняли под нами (двойное нажатие): казна возвращается, найм не начат.
        # Возврат — именно НАЧИСЛЕНИЕ: `save_resources` здесь затирал запас
        # значением затрат, и игрок терял всё, что у него было сверх цены найма.
        await db.apply_loot(player["vk_id"], costs, kind="hire",
                            note="найм {} ×{} не начат — казна возвращена".format(
                                u.title, count))
        await message.answer("Все очереди найма заняты — найм не начат, казна возвращена.")
        return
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
        await message.answer("У тебя нет «{}».".format(u.title), keyboard=kb_hire_menu())
        await db.set_menu(player["vk_id"], "hire")
        return
    want = max(1, int(count))
    if want >= 10 ** 9:
        want = have  # «распустить все <род>»: отпускаем всех, сколько есть
    elif want > have:
        # Просили больше, чем стоит в городе: отказываем, а не добираем
        # остаток. Иначе второе «распустить пехота 100» тихо снимало ещё 50.
        await message.answer("В городе только {} «{}» — столько не распустить.".format(
            have, u.title))
        return
    # Заявка на войско: два «распустить» подряд не отпустят одних и тех же
    # воинов дважды и не уведут счёт в минус.
    if not await db.take_army(player["vk_id"], {code: want}):
        await message.answer("Этих воинов уже распустили — взгляни в казарму.")
        return
    count = want
    refund = {r: int(v * count * 0.2) for r, v in unit_cost(u, player["nation"]).items()}
    refund = {r: v for r, v in refund.items() if v > 0}
    left = {}
    if refund:
        left = await db.apply_loot(player["vk_id"], refund, kind="dismiss",
                                   note="роспуск {} ×{}".format(u.title, count))
    words = "💸 Распущено: {} ×{}. Возвращено 20% затрат: {}.".format(
        u.title, count, fmt_cost(refund) if refund else "—")
    over = overflow_line(left)
    if over:
        words += "\n" + over
    await message.answer(words)
    await send_hire_menu(message, player)