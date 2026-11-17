"""Экраны внешних владений: карточка, захват, гарнизон."""

import re
import time

from vkbottle import Keyboard, Text

import config
import db
from game import detach
from game.units import UNIT_BY_CODE
from game.textfmt import headed, warriors
from screens.common import (
    RES_TITLES, army_lines, city_of, fmt_ago, fmt_duration, fmt_wait, kb_main_for,
    measures, split_army_local,
)
from screens.map import _menu_map_viewport
from screens.expeditions import select_army


# Стандартный выход на захват владения — десяток пехоты: тем же одним тапом,
# что «🚩 Отправить отряд» у кургана. Слабому становищу десятка хватает;
# на острог и гнездо ватага крепче, и отряд растёт под неё (`_quick_sortie`),
# но не до всей рати — город с войском остаётся.
STANDARD_CAPTURE = {"melee": 10}


def _garrison_squad(army: dict) -> dict:
    """Гарнизон в один тап: половина строя и до пяти обозников.

    Тот же расчёт — `detach.half`: город остаётся с войском, а владение
    получает столько, чтобы отбить малый отряд. Считает то же, что
    показывает карточка, поэтому обещанное и ушедшее сходятся.
    """
    return detach.half(army)


def _guard_line(tier, owner, total_g):
    """Строка об охране владения: за гарнизоном — счёт, у дикой ватаги — слово.

    Точного числа ватаги не называем никому (см. `game/intel`): её сила —
    жребий боя, и дозор видит её на глаз.
    """
    if total_g or owner:
        return "🛡 Гарнизон: {}".format(warriors(total_g))
    from game.estates import wild_guard_word
    return "🛡 Охрана: дикая ватага ({})".format(wild_guard_word(tier))


async def _owner_text(player, owner, x, y) -> str:
    """Кто хозяин владения: своё — «ты», чужое — имя из последнего дозора.

    Имя чужого хозяина знают только птицы (`screens/expeditions`), и доклад
    живёт до нового дозора: без него карточка говорит «другой игрок». Дозор
    стареет — это сказано рядом сроком; если владение с тех пор сменило
    хозяина, запись не выдаётся за правду.
    """
    if not owner:
        return "никто"
    if int(owner) == int(player["vk_id"]):
        return "ты"
    note = await db.get_intel_note(player["vk_id"], int(x), int(y))
    if not note:
        return "другой игрок"
    if int(note.get("owner_vk") or 0) != int(owner):
        return "сменился после дозора"
    # Давность доклада — словами и без пустых частей: «дозор 2 ч назад»,
    # а не «дозор 2 ч 0 мин назад» (см. `fmt_ago`).
    age = fmt_ago(max(0, int(time.time()) - int(note.get("seen_at") or 0)))
    return "{} · дозор {}".format(
        note.get("owner_line") or "другой игрок", age)


def _quick_sortie(free: dict, estate) -> dict:
    """Отряд на ничейное владение: под силу дикой ватаги, а не вся рать.

    Основа — тот же десяток пехоты, и его хватает на слабое становище.
    На племенной острог и разбойничье гнездо ватага крепче, поэтому бойцов
    больше ровно настолько, чтобы побить её худший жребий тира.
    """
    from game.estates import CAPTURE_TIERS, attack_power
    tier = next((t for t in CAPTURE_TIERS
                 if t.tier == int(estate.get("tier") or 1)), CAPTURE_TIERS[0])
    # Ватага держит только ничейное владение: у чужого хозяина без гарнизона
    # охраны на клетке нет, и десятка пехоты хватает.
    need = 0 if estate.get("vk_id") else tier.guard[1]
    squad = detach.pick(free, need_power=need, margin=1.0,
                        power=attack_power, floor=STANDARD_CAPTURE)
    # Ватага бросает жребий до верхней границы тира: не перекрыли её —
    # отряд не выходит, иначе бой проигран заранее.
    if need and attack_power(squad) < need:
        return {}
    return squad


async def handle_estate_card(message, player, x, y):
    estate = await db.get_estate_at(int(x), int(y))
    if not estate:
        await message.answer("Владение исчезло или уже захвачено.")
        return
    from game.estates import TYPE_BY_CODE, estate_income, estate_tier_income
    typ = TYPE_BY_CODE.get(estate.get("type"))
    if not typ:
        await message.answer("Это владение имеет неизвестный тип.")
        return
    garrisons = await db.get_garrisons_at(int(x), int(y))
    total_g = sum(sum(g.get("army", {}).values()) for g in garrisons)
    owner = estate.get("vk_id")
    guard_txt = _guard_line(estate.get("tier", 1), owner, total_g)
    # Уровень владения игроку не показываем — владения различают по добыче.
    lines = ["🏞 {}".format(typ.title), "📍 Координаты: ({}, {})".format(x, y), typ.desc, "💰 Доход: {} +{}/ч".format(RES_TITLES.get(typ.resource, typ.resource), estate_tier_income(typ, estate.get("tier", 1))), guard_txt]
    if typ.resource == "silver":
        # Серебряный промысел без гарнизона даёт половину — добычу надо стеречь.
        own_here = sum(sum(g.get("army", {}).values()) for g in garrisons
                       if int(g.get("owner_vk_id") or 0) == int(player["vk_id"]))
        if not own_here:
            lines.append("🛡 Без твоего гарнизона промысел даёт половину дохода.")
        if owner and int(owner) == int(player["vk_id"]):
            lines.append("🧂 Промысел не истекает.")
    elif owner and int(owner) == int(player["vk_id"]):
        # Обычную дачу продлевают за серебро: неделя сверху.
        from game.estates import HOLD_EXTEND_COST, HOLD_EXTEND_SEC
        lines.append("⏳ Продлить на {} дней — {} серебра.".format(
            HOLD_EXTEND_SEC // 86400, HOLD_EXTEND_COST))
    lines.append("👑 Владелец: {}".format(await _owner_text(player, owner, x, y)))
    # Чужая рать в пути: об этом стоит знать до боя, а не из вести о потере.
    inbound = await _incoming_siege(x, y, player["vk_id"])
    if inbound:
        lines.append("⚠ Рать в пути: будет через {}.".format(
            fmt_duration(max(0, inbound - int(time.time())))))
    kb = Keyboard()
    if owner and int(owner) == int(player["vk_id"]):
        # Состав гарнизона виден до нажатия — тот же расчёт, что и у кнопки.
        army = await db.get_army(player["vk_id"])
        squad = _garrison_squad({s: c for s, c in army.items() if c > 0})
        if squad:
            lines.append(headed("🛡 Пойдёт гарнизон:", army_lines(squad)))
        else:
            lines.append("⚠ Свободного войска нет — всё в походах и гарнизонах.")
        kb.row().add(Text("🛡 Гарнизон отрядом {} {}".format(x, y)))\
            .add(Text("🛡 Другим отрядом {} {}".format(x, y)))
        kb.row().add(Text("🛡 Гарнизон всей армией {} {}".format(x, y)))
        own_g = sum(sum(g.get("army", {}).values()) for g in garrisons if g["owner_vk_id"] == player["vk_id"])
        if own_g:
            kb.row().add(Text("🏠 Вернуть гарнизон {} {}".format(x, y)))\
                .add(Text("🏠 Вернуть половину {} {}".format(x, y)))
        # Продление срока — сток серебра, но только для обычных владений:
        # промысел живёт своим сроком.
        if typ.resource != "silver":
            kb.row().add(Text("⏳ Продлить владение {} {}".format(x, y)))
    elif total_g < 1:
        # Владение без гарнизона берут малым отрядом в один тап, как курган;
        # за стеной гарнизона нужен выбор состава — там открывается планировщик.
        kb.row().add(Text("⚔ Захватить отрядом {} {}".format(x, y)))
        kb.row().add(Text("⚔ Захватить всей армией {} {}".format(x, y)))
        # Состав виден до нажатия: один расчёт с `handle_estate_capture`.
        army = await db.get_army(player["vk_id"])
        squad = _quick_sortie({s: c for s, c in army.items() if c > 0}, estate)
        if squad:
            lines.append(headed("⚔ Пойдёт отряд:", army_lines(squad)))
        elif not estate.get("vk_id"):
            lines.append("🛡 Ватага сильнее всего войска.")
    else:
        kb.row().add(Text("⚔ Атаковать владение {} {}".format(x, y)))
    if not (owner and int(owner) == int(player["vk_id"])):
        # Чужое владение: кто хозяин и что стоит в гарнизоне, знают птицы.
        kb.row().add(Text("👁 Разведка {} {}".format(x, y)))
    kb.row().add(Text("🏠 Главная")).add(Text("Назад"))
    await message.answer("\n".join(lines), keyboard=kb.get_json())
    vp = _menu_map_viewport(player)
    await db.set_menu(player["vk_id"], "estate:{}:{}{}".format(x, y, ":map={}:{}".format(*vp) if vp else ""))


async def show_estate_capture_planner(message, player, x, y):
    """Экран выбора состава для захвата владения."""
    estate = await db.get_estate_at(int(x), int(y))
    if not estate:
        await message.answer("Владение исчезло или уже захвачено.")
        return
    from game.estates import TYPE_BY_CODE, estate_tier_income
    typ = TYPE_BY_CODE.get(estate.get("type"))
    if not typ:
        await message.answer("Это владение имеет неизвестный тип.")
        return
    owner = estate.get("vk_id")
    if owner and int(owner) == int(player["vk_id"]):
        await message.answer("Это уже твоё владение.")
        return
    garrisons = await db.get_garrisons_at(int(x), int(y))
    total_g = sum(sum(g.get("army", {}).values()) for g in garrisons)
    owner_txt = await _owner_text(player, owner, x, y)
    # Доступное войско — то, что лежит в городе (в походах уже списано):
    # игрок видит, что может отправить, и не «щупает» вслепую.
    army = await db.get_army(player["vk_id"])
    army_line = headed("⚔ Доступно войска:", army_lines(army)) if any(army.values()) else "⚠ Доступного войска нет — всё в походах и гарнизонах."
    lines = [
        "⚔ Захват владения — {}".format(typ.title),
        "📍 Координаты: ({}, {})".format(x, y),
        "💰 Доход: {} +{}/ч".format(RES_TITLES.get(typ.resource, typ.resource), estate_tier_income(typ, estate.get("tier", 1))),
        _guard_line(estate.get("tier", 1), owner, total_g),
        "👑 Владелец: {}".format(owner_txt),
        army_line,
        "",
        "Состав текстом:\n«владение захват {} {} пехота 10 обозники 2»".format(x, y),
    ]
    kb = Keyboard()
    if total_g < 1:
        kb.row().add(Text("⚔ Захватить отрядом {} {}".format(x, y)))
    kb.row().add(Text("⚔ Захватить всей армией {} {}".format(x, y)))
    kb.row().add(Text("🏠 Главная")).add(Text("Назад"))
    await message.answer("\n".join(lines), keyboard=kb.get_json())
    vp = _menu_map_viewport(player)
    await db.set_menu(player["vk_id"], "estatecap:{}:{}{}".format(x, y, ":map={}:{}".format(*vp) if vp else ""))


async def handle_estate_capture(message, player, x, y, full=False, selected=None, quick=False):
    estate = await db.get_estate_at(int(x), int(y))
    if not estate:
        await message.answer("Владение исчезло или уже захвачено.")
        return
    if estate.get("vk_id") and int(estate["vk_id"]) == int(player["vk_id"]):
        await message.answer("Это уже твоё владение.")
        return
    # Владения своей и союзной братчины неприкосновенны, как и их города.
    if estate.get("vk_id"):
        from screens.attacks import _clan_relation
        rel, _cname = await _clan_relation(player, {"vk_id": estate["vk_id"]})
        if rel == "same":
            await message.answer("🛡 Это владение твоей братчины.")
            return
        if rel == "alliance":
            await message.answer("🤝 Это владение союзной братчины.")
            return
    if quick:
        # Кнопка «отрядом»: отряд под дикую ватагу этого владения. Если
        # гарнизон успел встать, пока экран был открыт, — открываем выбор
        # состава, а не бросаем малый отряд под стену.
        if sum(sum(g.get("army", {}).values()) for g in await db.get_garrisons_at(int(x), int(y))):
            await show_estate_capture_planner(message, player, x, y)
            return
    elif not full and selected is None:
        await show_estate_capture_planner(message, player, x, y)
        return
    army = await db.get_army(player["vk_id"])
    busy = await db.get_army_busy(player["vk_id"])
    # Войско в походах и экспедициях уже списано из армии города при отправке,
    # поэтому свободная рать — ровно та, что лежит в городе. busy остаётся
    # только для диагностики в отказе ниже.
    free = {s: c for s, c in army.items() if c > 0}
    if quick:
        sent = _quick_sortie(free, estate)
        auto_full = False
    elif full:
        sent = dict(free)
        auto_full = False
    else:
        requested = selected or {}
        sent = select_army(free, requested, True)
        # Если запрошенные роды сейчас в походе, но есть другие свободные
        # боевые воины — набираем то же число бойцов из них, а не отвечаем
        # «нет войск» при полном городе.
        auto_full = False
        want_combat = sum(v for k, v in requested.items() if k != "carrier")
        have_combat = sum(v for k, v in sent.items() if k != "carrier")
        if have_combat < want_combat and requested:
            from game.battle import COMBAT_SLOTS
            extra = want_combat - have_combat
            for code in list(COMBAT_SLOTS) + ["healer", "caster"]:
                if extra <= 0:
                    break
                avail = free.get(code, 0) - sent.get(code, 0)
                if avail > 0:
                    take = min(avail, extra)
                    sent[code] = sent.get(code, 0) + take
                    extra -= take
            auto_full = True
    combat = {k: v for k, v in sent.items() if k != "carrier" and v > 0}
    if not combat:
        if not any(free.values()):
            # Диагностика в отказе: игрок видит, где, по мнению бота, его войско.
            from game.units import UNIT_BY_CODE as _UBC
            busy_txt = ", ".join("{} ×{}".format(_UBC[c].title if _UBC.get(c) else c, n)
                                 for c, n in sorted(busy.items()) if n) or "нет"
            await message.answer("Всё войско уже в походе.\nВне города сейчас: {}.".format(busy_txt))
        elif (quick and not estate.get("vk_id")
              and any(free.get(c) for c in ("melee", "cavalry", "ranged",
                                            "flying", "mercenary"))):
            await message.answer("Ватага сильнее всего войска.")
        else:
            await message.answer("В городе нет боевых воинов для захвата.")
        return
    # Заявка на войско: два нажатия подряд не должны вывести одну рать дважды.
    if not await db.take_army(player["vk_id"], sent):
        await message.answer("Войско уже ушло.")
        return
    from game.worldmap import distance, travel_seconds
    from game import march
    dist = distance(player["map_x"], player["map_y"], x, y)
    dur = travel_seconds(player["map_x"], player["map_y"], x, y, config.MARCH_BASE_ATTACK, config.MARCH_PER_DIST_ATTACK,
                         speed_mult=await march.speed_mult(player["vk_id"]), army=sent)
    try:
        m = await db.start_march(player["vk_id"], int(x), int(y), sent, int(time.time()) + dur, kind="estate_capture")
    except Exception:
        for slot, count in sent.items():
            await db.add_army(player["vk_id"], slot, count)
        await message.answer("Не удалось отправить поход: войско осталось дома.")
        return
    # Витязи идут на захват владения, только если оно принадлежит игроку
    # (PvP). Дикое владение (владелец «никто») — PvE, герой остаётся дома.
    if estate.get("vk_id"):
        from game.heroes import heroes_for_army
        codes = heroes_for_army(await db.get_heroes(player["vk_id"]), sent)
        if codes:
            await db.bind_heroes(player["vk_id"], "march:{}".format(m["id"]), codes)
    from game.estates import TYPE_BY_CODE as _TBC
    _t = _TBC.get(estate.get("type"))
    _title = _t.title if _t else estate.get("type", "владение")
    remain = {code: army.get(code, 0) - sent.get(code, 0) for code in army}
    remain_txt = ", ".join("{} ×{}".format(UNIT_BY_CODE[k].title, v) for k, v in remain.items() if v > 0) if any(remain.values()) else "город остался без войска"
    sent_txt = ", ".join("{} ×{}".format(UNIT_BY_CODE[k].title, v) for k, v in sent.items())
    if auto_full:
        head = "Выбранные роды в походе. Захват идёт свободным войском:"
    else:
        head = "Состав:"
    await message.answer("⚔ Отряд выступил на захват владения «{}» ({}, {}).\n{} {}.\n🏠 В городе осталось: {}.\n⏳ В пути {}.".format(_title, x, y, head, sent_txt, remain_txt, fmt_duration(dur)))


async def handle_estate_garrison(message, player, x, y, full=False, selected=None,
                                quick=False):
    estate = await db.get_estate_at(int(x), int(y))
    if not estate or int(estate.get("vk_id") or -1) != int(player["vk_id"]):
        await message.answer("Это не твоё владение или оно исчезло.")
        return
    army = await db.get_army(player["vk_id"])
    free = {s: c for s, c in army.items() if c > 0}
    if selected is None and not full and not quick:
        # Выбор состава: что есть в городе, что уйдёт гарнизоном по умолчанию
        # и как назвать своё число.
        lines = ["🛡 Гарнизон владения ({},{})".format(x, y)]
        squad = _garrison_squad(free)
        if squad:
            lines.append(headed("🛡 Пойдёт гарнизон:", army_lines(squad)))
        if free:
            lines.append(headed("⚔ Доступно войска:", army_lines(free)))
        else:
            lines.append("⚠ Доступного войска нет — всё в походах и гарнизонах.")
        lines.append("\nФормат: «гарнизон {} {} пехота 10 обозники 2»".format(x, y))
        kb = Keyboard()
        if squad:
            kb.row().add(Text("🛡 Гарнизон отрядом {} {}".format(x, y)))
        kb.row().add(Text("🛡 Гарнизон всей армией {} {}".format(x, y)))
        kb.row().add(Text("🏠 Главная")).add(Text("Назад"))
        await message.answer("\n".join(lines), keyboard=kb.get_json())
        vp = _menu_map_viewport(player)
        await db.set_menu(player["vk_id"], "estate_garrison:{}:{}{}".format(x, y, ":map={}:{}".format(*vp) if vp else ""))
        return
    # Войско в походах уже списано из армии города — свободны все, кто дома.
    if full:
        sent = dict(free)
    elif quick:
        sent = _garrison_squad(free)
    else:
        requested = selected or {}
        sent = select_army(free, requested, True)
        # Запрошенный род занят, но есть другие свободные боевые воины —
        # набираем то же число бойцов из них.
        want_combat = sum(v for k, v in requested.items() if k != "carrier")
        have_combat = sum(v for k, v in sent.items() if k != "carrier")
        if have_combat < want_combat and requested:
            from game.battle import COMBAT_SLOTS
            extra = want_combat - have_combat
            for code in list(COMBAT_SLOTS) + ["healer", "caster"]:
                if extra <= 0:
                    break
                avail = free.get(code, 0) - sent.get(code, 0)
                if avail > 0:
                    take = min(avail, extra)
                    sent[code] = sent.get(code, 0) + take
                    extra -= take
    if not sent:
        await message.answer("Нет свободного войска для гарнизона — всё уже в походе.")
        return
    # Заявка на войско: два нажатия подряд не должны вывести одну рать дважды.
    if not await db.take_army(player["vk_id"], sent):
        await message.answer("Войско уже ушло.")
        return
    from game.worldmap import distance, travel_seconds
    from game import march
    dist = distance(player["map_x"], player["map_y"], x, y)
    dur = travel_seconds(player["map_x"], player["map_y"], x, y, config.MARCH_BASE_REINFORCE, config.MARCH_PER_DIST_REINFORCE,
                         speed_mult=await march.speed_mult(player["vk_id"]), army=sent)
    try:
        m = await db.start_march(player["vk_id"], int(x), int(y), sent, int(time.time()) + dur, kind="estate_garrison")
    except Exception:
        for slot, count in sent.items():
            await db.add_army(player["vk_id"], slot, count)
        await message.answer("Не удалось отправить гарнизон: войско осталось дома.")
        return
    # Витязь уезжает с гарнизоном охранять владение (при прибытии он
    # перепривязывается на сам гарнизон).
    from game.heroes import heroes_for_army
    codes = heroes_for_army(await db.get_heroes(player["vk_id"]), sent)
    if codes:
        await db.bind_heroes(player["vk_id"], "march:{}".format(m["id"]), codes)
    await message.answer("🛡 Гарнизон выступил к владению ({},{}). Состав: {}. Путь {}.".format(
        x, y, ", ".join("{} ×{}".format(UNIT_BY_CODE[k].title, v) for k, v in sent.items()), fmt_duration(dur)))


async def _incoming_siege(x, y, vk_id) -> int:
    """Когда дойдёт чужая рать на захват этой клетки; 0 — никого нет в пути."""
    now = int(time.time())
    soon = [int(m["ready_at"]) for m in await db.get_active_marches(now)
            if (int(m["x"]), int(m["y"])) == (int(x), int(y))
            and m["kind"] == "estate_capture"
            and int(m["vk_id"]) != int(vk_id)]
    return min(soon) if soon else 0


async def handle_estate_garrison_return(message, player, x=None, y=None, half=False):
    # Без координат — старое поведение (вернуть ВСЕ гарнизоны); с координатами —
    # только гарнизон конкретного владения: игрок жалался, что «вернуть» из одной
    # вотчины отзывает войска из всех разом.
    garrisons = await db.get_own_garrisons(player["vk_id"])
    if x is not None and y is not None:
        garrisons = [g for g in garrisons if int(g["x"]) == int(x) and int(g["y"]) == int(y)]
    if not garrisons:
        await message.answer("Здесь нет твоего гарнизона." if x is not None else "Твоих гарнизонов нет.")
        return
    # Возврат и удаление строк — одной транзакцией: краш между ними не
    # оставит «двойной» гарнизон, который вернул бы войско ещё раз.
    if x is not None and y is not None:
        if half:
            taken = await db.return_garrison_half(player["vk_id"], int(x), int(y))
            if not taken:
                await message.answer("🏠 Делить нечего: в гарнизоне по одному воину.")
                return
            await message.answer("🏠 Гарнизон ({}, {}): домой ушла половина — {}.".format(
                x, y, warriors(sum(taken.values()))))
            return
        total = await db.return_garrison_at(player["vk_id"], int(x), int(y))
        await message.answer("🏠 Гарнизон ({}, {}) возвращён домой: {}.".format(
            x, y, warriors(total)))
    else:
        total = await db.return_garrisons_home(player["vk_id"])
        await message.answer("🏠 Гарнизоны возвращены: {}.".format(warriors(total)))


async def handle_estate_extend(message, player, x, y):
    """Продление своего владения за серебро — сток для обычных дач. Промыслы

    не продлевают: серебро — редкая добыча, и держат её силой, а не выкупом.
    """
    from game.estates import HOLD_EXTEND_COST, HOLD_EXTEND_SEC, TYPE_BY_CODE
    estate = await db.get_estate_at(int(x), int(y))
    if not estate or int(estate.get("vk_id") or 0) != int(player["vk_id"]):
        await message.answer("Это не твоё владение.")
        return
    typ = TYPE_BY_CODE.get(estate.get("type"))
    if typ is not None and typ.resource == "silver":
        await message.answer("Это владение продлить нельзя.")
        return
    if int(player.get("silver") or 0) < HOLD_EXTEND_COST:
        await message.answer("Нужно {} серебра.".format(HOLD_EXTEND_COST))
        return
    if not await db.spend_resources(player["vk_id"], {"silver": HOLD_EXTEND_COST},
                                    kind="estate", note="продление владения"):
        await message.answer("Не удалось списать серебро.")
        return
    await db.extend_estate(estate["id"], HOLD_EXTEND_SEC)
    fresh = await db.get_estate_at(int(x), int(y))
    left = max(0, int((fresh.get("expires_at") or 0) - time.time()))
    await message.answer("⏳ Владение ({}, {}) продлено: в запасе {}.".format(
        x, y, fmt_duration(left)))


# Сколько владений влезает на одну страницу экрана «🏞 Владения». Список растёт
# вместе с делами игрока (у владельца 44 дачи — 3843 знака), поэтому он листается
# страницами, а не уезжает несколькими сообщениями подряд.
ESTATES_PER_PAGE = 8

# Подпись кнопки листания несёт номер страницы в себе («◀ Владения 2/6»): старая
# кнопка из истории всё равно открывает ту страницу, что на ней написана.
_PAGE_RE = re.compile(r"[◀▶]?\s*владения\s+(\d+)\s*/\s*(\d+)\s*[◀▶]?")


def resolve_estates_page(command):
    """Номер страницы из подписи кнопки листания; None — это не листание."""
    m = _PAGE_RE.fullmatch((command or "").strip())
    return int(m.group(1)) if m else None


def _estates_pager(page, pages):
    kb = Keyboard(inline=True).row()
    if page > 1:
        kb.add(Text("◀ Владения {}/{}".format(page - 1, pages)))
    if page < pages:
        kb.add(Text("Владения {}/{} ▶".format(page + 1, pages)))
    return kb.get_json()


async def send_estates_menu(message, player, page=1):
    from game.estates import TYPE_BY_CODE, estate_income, estate_tier_income
    estates = await db.get_estates(player["vk_id"])
    # Гарнизонные клетки — тот же расчёт, что в тике: варница без своего
    # гарнизона даёт половину, и на экране должно стоять то же число.
    own_cells = {(g.get("x"), g.get("y")) for g in await db.get_own_garrisons(player["vk_id"])}
    income = estate_income(estates, garrison_cells=own_cells)
    salt = []
    for e in estates:
        _t = TYPE_BY_CODE.get(e.get("type"))
        if _t is not None and _t.resource == "silver":
            salt.append(e)
    pages = max(1, (len(estates) + ESTATES_PER_PAGE - 1) // ESTATES_PER_PAGE)
    page = min(max(1, int(page or 1)), pages)
    start = (page - 1) * ESTATES_PER_PAGE
    lines = ["🏞 Внешние владения — {}".format(city_of(player))]
    if pages > 1:
        lines.extend(measures("📄 Страница {} из {}".format(page, pages),
                              [("владений", len(estates))]))
    lines.append("Доход владений:")
    lines.extend("  {} +{}/ч".format(RES_TITLES.get(r, r), v) for r, v in income.items())
    if salt:
        from game.estates import SILVER_ESTATE_CAP
        lines.append("🧂 Соляные промыслы: {} из {}".format(
            len(salt), SILVER_ESTATE_CAP))
    now = int(time.time())
    for i, e in enumerate(estates[start:start + ESTATES_PER_PAGE], start + 1):
        typ = TYPE_BY_CODE.get(e.get("type"))
        left = max(0, int((e.get("expires_at") or now) - now))
        garrison = sum(sum(g["army"].values()) for g in await db.get_garrisons_at(e["x"], e["y"]) if g["owner_vk_id"] == player["vk_id"])
        lines.append("\n{}. {}".format(i, typ.title if typ else e.get("type")))
        if typ is not None and typ.resource == "silver":
            term = ("🧂 Промысел", "не истекает")
        else:
            term = ("⏳ Срок", fmt_wait(left))
        lines.extend(measures(None, [
            ("📍 Координаты", "({}, {})".format(e.get("x"), e.get("y"))),
            term,
            ("💰 Доход", "{} +{}/ч".format(
                RES_TITLES.get(typ.resource, typ.resource) if typ else "ресурс",
                estate_tier_income(typ, e.get("tier", 1)) if typ else 0)),
            ("🛡 Гарнизон", garrison or "нет"),
        ]))
    if not estates:
        lines.append("Пока никаких внешних владений нет.")
    else:
        lines.append("\nГарнизон владения — с карты.")
    await message.answer("\n".join(lines),
                         keyboard=(_estates_pager(page, pages) if pages > 1
                                   else await kb_main_for(player)))
    await db.set_menu(player["vk_id"], "estates")