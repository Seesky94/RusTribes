"""Походы и осады: атака, вылазка, деблокада, подмога, шпионаж, осада."""

import time

from vkbottle import Keyboard, Text

import config
import db
from game import worldmap
from game.nations import NATIONS
from game.buildings import spy_speed_mult
from game.units import UNIT_BY_CODE
from game.messaging import notify
from screens.common import _as_dict, fmt_army, fmt_duration, split_army_local
from screens.map import _menu_map_viewport
from screens.expeditions import select_army
from screens.camp import show_camp_card

KIND_LABELS = {
    "attack": ("⚔", "Поход", "поход"),
    "raid": ("⚡", "Налёт", "налёт"),
    "rob": ("💰", "Грабёж", "грабёж"),
    "slaves": ("⛓", "Захват рабов", "рабы"),
    "siege": ("⚔", "Осада", "осада"),
    "sortie": ("🏹", "Вылазка", "вылазка"),
    "relief": ("🕊", "Деблокада", "деблокада"),
    "reinforce": ("🛡", "Подмога", "подмога"),
}


async def try_attack(message, player, x, y, requested=None, march_kind="attack", full=False):
    # Сначала проверяем город, затем лагерь ватаги в этой точке.
    from screens.camp import try_destroy_camp
    camp = await db.get_camp_at(int(x), int(y))
    if camp:
        await try_destroy_camp(message, player, x, y, requested=requested, full=full)
        return
    target = await db.get_city_at(int(x), int(y))
    if not target:
        await message.answer("Там глушь — некого атаковать.")
        return
    if int(target["vk_id"]) == int(player["vk_id"]):
        await message.answer("Себя пугать походом?")
        return
    # Мирные цели: своя братчина и союзники неприкосновены.
    # Подмога (kind="reinforce") для союзников разрешена — это не бой.
    rel, _name = await _clan_relation(player, target)
    if rel in ("same", "alliance") and march_kind != "reinforce":
        if rel == "same":
            await message.answer("🛡 Это городище твоей братчины — своим не ходим с мечом. Зато можно отправить 🛡 подмогу.")
        else:
            await message.answer("🤝 «{}» — союзная братчина. Нельзя нападать на союзников.\nЗато можно отправить 🛡 подмогу: «подмога {} {}».".format(_name, x, y))
        return
    if march_kind in ("rob", "slaves"):
        limit = config.ROB_MAX_PER_DAY if march_kind == "rob" else config.SLAVE_MAX_PER_DAY
        if await db.count_recent_raids(player["vk_id"], x, y, 24 * 3600) >= limit:
            what = "грабежа" if march_kind == "rob" else "набега за полоном"
            await message.answer("На этот город уже было {} {} за сутки.".format(limit, what))
            return
    army = await db.get_army(player["vk_id"])
    busy = await db.get_army_busy(player["vk_id"])
    # Рать в походах и экспедициях уже списана из армии города при отправке,
    # поэтому свободное войско — ровно то, что лежит в городе. busy нужен
    # только для диагностики в отказе ниже (и на экране «Армия»).
    free = {s: c for s, c in army.items() if c > 0}
    sent = dict(free) if full else select_army(free, requested or split_army_local(free)[0], True)
    if not sent:
        busy_txt = ", ".join("{} ×{}".format(UNIT_BY_CODE[c].title if UNIT_BY_CODE.get(c) else c, n)
                               for c, n in sorted(busy.items()) if n) or "нет"
        await message.answer("Всё войско уже в походе. Дождись возвращения.\nВне города сейчас: {}.".format(busy_txt))
        return
    for slot, cnt in sent.items():
        await db.add_army(player["vk_id"], slot, -cnt)
    dist = worldmap.distance(player["map_x"], player["map_y"], target["map_x"], target["map_y"])
    # «Свиток быстрых ног» ускоряет и боевые марши, а не только разведку.
    from game import scrolls as sc_mod
    dur = worldmap.travel_seconds(player["map_x"], player["map_y"], target["map_x"], target["map_y"],
                                  config.MARCH_BASE_ATTACK, config.MARCH_PER_DIST_ATTACK,
                                  speed_mult=await sc_mod.speed_mult(player["vk_id"]),
                                  army=sent)
    try:
        m = await db.start_march(player["vk_id"], target["map_x"], target["map_y"], sent, int(time.time()) + dur, kind=march_kind)
    except Exception:
        for slot, cnt in sent.items():
            await db.add_army(player["vk_id"], slot, cnt)
        await message.answer("Не удалось отправить поход: войско сохранено.")
        return
    # Именные витязи уходят только в PvP-походы (атака, грабёж, рабы, осада, подмога).
    if march_kind in ("attack", "rob", "slaves", "siege", "reinforce"):
        from game.heroes import heroes_for_army
        codes = heroes_for_army(await db.get_heroes(player["vk_id"]), sent)
        if codes:
            await db.bind_heroes(player["vk_id"], "march:{}".format(m["id"]), codes)
    if march_kind in ("rob", "slaves"):
        await db.log_raid(player["vk_id"], target["vk_id"], x, y)
    # Стена у цели: предупреждаем сразу, а не после боя. Пролом делают осадным
    # обозом (марш «Осада») — без него стену можно только оцарапать.
    wall_note = ""
    if march_kind in ("attack", "siege", "slaves"):
        target_levels = await db.get_levels(target["vk_id"])
        wall_level = target_levels.get("chastokol", {}).get("level", 0)
        if wall_level:
            from game.wall import wall_title
            if march_kind == "siege":
                wall_note = "\n🏰 У цели {}: осадный обоз в походе — стена под ударом.".format(
                    wall_title(wall_level))
            else:
                wall_note = ("\n🏰 У цели {}: без осадного обоза (марш «Осада») "
                             "пролома не сделать.").format(wall_title(wall_level))
    emoji, title, _ = KIND_LABELS.get(march_kind, KIND_LABELS["attack"])
    await message.answer("{} {} на «{}» выступил. Состав: {}. Путь {}.{}".format(
        emoji, title, target["city_name"],
        ", ".join("{} ×{}".format(UNIT_BY_CODE[k].title, v) for k, v in sent.items()),
        fmt_duration(dur), wall_note))


async def try_sortie(message, player, x, y, requested=None, full=False):
    """Вылазка: защитник бьёт по осадному кольцу своего города."""
    city = await db.get_city_at(int(x), int(y))
    if not city or int(city["vk_id"]) != int(player["vk_id"]):
        await message.answer("Вылазку можно делать только из своего города под осадой.")
        return
    siege = await db.get_siege_for_target(city["vk_id"])
    if not siege:
        await message.answer("Твой город не осаждают — вылазку делают под осадой.")
        return
    army = await db.get_army(player["vk_id"])
    free = {s: c for s, c in army.items() if c > 0}
    sent = dict(free) if full else select_army(free, requested or split_army_local(free)[0], True)
    if not sent:
        await message.answer("Всё войско уже в походе.")
        return
    for slot, cnt in sent.items():
        await db.add_army(player["vk_id"], slot, -cnt)
    from game import scrolls as sc_mod
    dur = 120 + worldmap.travel_seconds(player["map_x"], player["map_y"], int(x), int(y),
                                        config.MARCH_BASE_ATTACK, config.MARCH_PER_DIST_ATTACK,
                                        speed_mult=await sc_mod.speed_mult(player["vk_id"]),
                                        army=sent)
    try:
        m = await db.start_march(player["vk_id"], int(x), int(y), sent, int(time.time()) + dur, kind="sortie")
    except Exception:
        for slot, cnt in sent.items():
            await db.add_army(player["vk_id"], slot, cnt)
        await message.answer("Не удалось выступить: войско сохранено.")
        return
    from game.heroes import heroes_for_army
    codes = heroes_for_army(await db.get_heroes(player["vk_id"]), sent)
    if codes:
        await db.bind_heroes(player["vk_id"], "march:{}".format(m["id"]), codes)
    await message.answer("🏹 Вылазка выступила. Состав: {}. Путь {}.".format(
        ", ".join("{} ×{}".format(UNIT_BY_CODE[k].title, v) for k, v in sent.items()), fmt_duration(dur)))


async def try_relief(message, player, x, y, requested=None, full=False):
    """Деблокада: союзник бьёт по осадному кольцу чужого города."""
    city = await db.get_city_at(int(x), int(y))
    if not city:
        await message.answer("Там нет города под осадой.")
        return
    siege = await db.get_siege_for_target(city["vk_id"])
    if not siege:
        await message.answer("«{}» не под осадой — деблокировать нечего.".format(city["city_name"]))
        return
    army = await db.get_army(player["vk_id"])
    free = {s: c for s, c in army.items() if c > 0}
    sent = dict(free) if full else select_army(free, requested or split_army_local(free)[0], True)
    if not sent:
        await message.answer("Всё войско уже в походе.")
        return
    for slot, cnt in sent.items():
        await db.add_army(player["vk_id"], slot, -cnt)
    from game import scrolls as sc_mod
    dur = 120 + worldmap.travel_seconds(player["map_x"], player["map_y"], int(x), int(y),
                                        config.MARCH_BASE_ATTACK, config.MARCH_PER_DIST_ATTACK,
                                        speed_mult=await sc_mod.speed_mult(player["vk_id"]),
                                        army=sent)
    try:
        m = await db.start_march(player["vk_id"], int(x), int(y), sent, int(time.time()) + dur, kind="relief")
    except Exception:
        for slot, cnt in sent.items():
            await db.add_army(player["vk_id"], slot, cnt)
        await message.answer("Не удалось выступить: войско сохранено.")
        return
    from game.heroes import heroes_for_army
    codes = heroes_for_army(await db.get_heroes(player["vk_id"]), sent)
    if codes:
        await db.bind_heroes(player["vk_id"], "march:{}".format(m["id"]), codes)
    await message.answer("🕊 Деблокада выступила к {}. Состав: {}. Путь {}.".format(
        city["city_name"], ", ".join("{} ×{}".format(UNIT_BY_CODE[k].title, v) for k, v in sent.items()), fmt_duration(dur)))


async def _clan_relation(player, target):
    """(статус, название братчины): статус отношений братчин игрока и цели."""
    pclan = await db.get_member_clan(player["vk_id"])
    tclan = await db.get_member_clan(target["vk_id"])
    if not pclan or not tclan:
        return (None, None)
    if int(pclan["id"]) == int(tclan["id"]):
        return ("same", tclan["name"])
    rel = await db.get_diplomacy(pclan["id"], tclan["id"])
    if rel and rel["kind"] == "alliance":
        return ("alliance", tclan["name"])
    if rel and rel["kind"] == "war":
        return ("war", tclan["name"])
    return (None, None)


async def _defense_block(vk_id, x, y) -> list:
    """Итоговая оборона города: сколько воинов и какая мощь — с чужой подмогой.

    Считает тем же числом, что и настоящий бой за город: своё войско плюс все
    стоящие гарнизоны, с науками, реликвиями, знаменем, Двором волхвов,
    витязями и стенами владельца (game.raids.city_defense). Без этой строки
    игрок видел только своё войско и не знал, что подмога тоже держит удар.
    """
    from game.raids import city_defense
    d = await city_defense(int(vk_id), int(x), int(y))
    if d["warriors"] <= 0:
        return ["🛡 Оборона: пусто — в городе нет войска."]
    lines = ["🛡 Оборона: {} воинов · мощь {}".format(d["warriors"], d["power"])]
    parts = ["своё войско {}".format(d["own_warriors"])]
    if d["help_warriors"]:
        parts.append("подмога {}".format(d["help_warriors"]))
    lines.append("   " + " · ".join(parts))
    return lines


async def _wall_block(vk_id) -> list:
    """Стена города: уровень, прочность и что она даёт обороне — столбиком.

    Разведка и карточка города показывают стену заранее (`game.wall`), чтобы
    игрок знал, за что берётся: сколько прочности ломать и какие перки держат
    оборону. Список идёт по пункту на строку: на верхних уровнях перков так
    много, что одной строкой они уезжали за край экрана.
    """
    from game.wall import defense_lines, wall_title
    levels = await db.get_levels(int(vk_id))
    level = levels.get("chastokol", {}).get("level", 0)
    lines = defense_lines(level, await db.get_sciences(int(vk_id)),
                          head="🏰 {}".format(wall_title(level)))
    return lines or ["🏰 Стены нет: пролом делать не нужно."]


async def _city_help_block(player, x, y) -> tuple[list, bool]:
    """Кто уже стоит и кто идёт подмогой к этой точке.

    Возвращает (строки для карточки, есть ли там моя рать гарнизоном).
    Видна вся подмога, и чужая, и своя: игрок жаловался, что отправленная
    рать «пропала» — на карточке города её до сих пор не было. Идущие рати
    подписаны, откуда они вышли и когда прибудут.
    """
    me = int(player["vk_id"])
    x, y = int(x), int(y)

    def fold(bucket: dict, owner, army: dict) -> None:
        if not army:
            return
        slots = bucket.setdefault(int(owner), {})
        for code, count in army.items():
            if count:
                slots[code] = slots.get(code, 0) + count

    standing, coming, eta = {}, {}, {}
    for g in await db.get_garrisons_at(x, y):
        fold(standing, g.get("owner_vk_id") or 0, g.get("army") or {})
    now = int(time.time())
    for march in await db.get_all_marches():
        if march.get("kind") != "reinforce":
            continue
        if (int(march["x"]), int(march["y"])) != (x, y):
            continue
        owner = int(march["vk_id"])
        fold(coming, owner, march.get("army") or {})
        ready = int(march.get("ready_at") or 0)
        if ready and (owner not in eta or ready < eta[owner]):
            eta[owner] = ready

    lines = []
    for owner, army in sorted(standing.items()):
        if owner == me:
            lines.append("🛡 Твой гарнизон здесь: {}".format(fmt_army(army) or "—"))
            continue
        who = _as_dict(await db.get_player(owner))
        lines.append("🛡 Стоит подмога от «{}»: {}".format(
            (who or {}).get("name") or "Кто-то", fmt_army(army) or "—"))
    for owner, army in sorted(coming.items()):
        who = _as_dict(await db.get_player(owner))
        name = (who or {}).get("name") or "Кто-то"
        # Откуда вышла рать: назовём город отправителя, чтобы было понятно,
        # откуда именно придёт подмога.
        origin = ""
        if who and who.get("map_x") is not None:
            home = _as_dict(await db.get_city_at(int(who["map_x"]), int(who["map_y"])))
            if home:
                origin = " из «{}»".format(home["city_name"])
        left = fmt_duration(max(0, (eta.get(owner) or now) - now)) if eta.get(owner) else "неизвестно"
        if owner == me:
            head = "🛡 Твоя подмога в пути"
        else:
            head = "🛡 Идёт подмога от «{}»".format(name)
        lines.append("{}: {}{} — через {}".format(head, fmt_army(army) or "—", origin, left))
    return lines, bool(standing.get(me))


async def _show_friendly_card(message, player, target, x, y, rel, clan_name,
                               own=False, siege=None):
    """Карточка своего/союзного города: оборона, подмога и мир вместо атак.

    own=True — это карточка собственного города игрока: тогда видна и осада,
    с вылазкой. Иначе — город братчины или союзника.
    """
    kb = Keyboard()
    defense_lines = await _defense_block(target["vk_id"], x, y)
    # Вся подмога у этого города: чужая и своя, стоящая и идущая. Свою рать
    # тут же можно отозвать домой — не только на экране Армии, но и там,
    # куда игрок естественно смотрит.
    help_lines, own_garrison = await _city_help_block(player, x, y)
    if own:
        head = "🏰 «{}» ({},{}) — твой город.".format(target["city_name"], x, y)
        sub = "Здесь стоит твоё войско; чужая подмога держит оборону вместе с ним."
    elif rel == "alliance":
        head = "🤝 «{}» ({},{}) — городище союзной братчины «{}».".format(
            target["city_name"], x, y, clan_name or "союзник")
        sub = "С союзниками не воюют. Рать можно только привести на подмогу."
    else:
        head = "🏰 «{}» ({},{}) — это городище твоей братчины.".format(target["city_name"], x, y)
        sub = "Своим не воюют и в полон не берут. Рать можно привести подмогой."
    lines = list(defense_lines)
    lines.extend(await _wall_block(target["vk_id"]))
    free = 0
    if own and siege:
        now = int(time.time())
        free = sum((await db.get_army(player["vk_id"])).values())
        lines.append("⏳ Город осаждён: ещё {} · припасы осаждающих {}% · 🏹 для вылазки свободно {} воинов".format(
            fmt_duration(max(0, siege["ends_at"] - now)), siege["supplies"], free))
        # Сила осадного войска — по разведке: числа примерные, точность
        # доклада считает game/intel.py по обеим сторонам.
        from game import intel
        _spread = intel.spread_of(await intel.viewer_intel(player["vk_id"]),
                                  await intel.target_deception(siege["attacker_vk_id"]))
        guess, b_total = intel.approx_army_lines(
            siege.get("army") or {}, _spread,
            rng=intel.report_rng("siege", siege["attacker_vk_id"]))
        if b_total:
            b_lines = intel.living_units(guess, _spread)
            lines.append("⚔ Осадное войско — {} ({}):\n  {}".format(
                intel.living_total(b_total, _spread), intel.intel_phrase(_spread),
                " · ".join(b_lines)))
    elif siege:
        now = int(time.time())
        lines.append("⏳ Город осаждён: ещё {} · припасы осаждающих {}%".format(
            fmt_duration(max(0, siege["ends_at"] - now)), siege["supplies"]))
    lines.extend(help_lines)
    if lines:
        sub += "\n" + "\n".join(lines)
    kb.row().add(Text("🛡 Подмога {} {}".format(x, y)))
    if own and siege:
        kb.row().add(Text("🏹 Вылазка ({} воинов) {} {}".format(free, x, y)))
        kb.row().add(Text("🏹 Вылазка всей армией {} {}".format(x, y)))
    elif rel == "alliance" and siege:
        kb.row().add(Text("🕊 Деблокада {} {}".format(x, y)))
        kb.row().add(Text("🕊 Деблокада всей армией {} {}".format(x, y)))
    if own_garrison:
        kb.row().add(Text("🏠 Вернуть мою подмогу {} {}".format(x, y)))
    kb.row().add(Text("Назад"))
    await message.answer("{}\n{}".format(head, sub), keyboard=kb.get_json())
    vp = _menu_map_viewport(player)
    await db.set_menu(player["vk_id"], "city:{}:{}{}".format(x, y, ":map={}:{}".format(*vp) if vp else ""))


async def show_city_card(message, player, x, y):
    target = _as_dict(await db.get_city_at(int(x), int(y)))
    if not target:
        await message.answer("На ({},{}) больше нет города.".format(x, y))
        return
    is_own = int(target["vk_id"]) == int(player["vk_id"])
    siege = await db.get_siege_for_target(target["vk_id"])
    rel, clan_name = await _clan_relation(player, target)
    if is_own:
        # Свой город: оборона вместе с чужой подмогой, а под осадой — вылазка.
        # Раньше карточку своего города без осады не показывали вовсе.
        await _show_friendly_card(message, player, target, x, y, "same", clan_name,
                                  own=True, siege=siege)
        return
    if rel in ("same", "alliance"):
        # Дружественная карточка: вместо атакующих кнопок — оборона, подмога
        # (и деблокада, если город под осадой). Разведывать своих не даём.
        await _show_friendly_card(message, player, target, x, y, rel, clan_name, siege=siege)
        return
    # Войско на глаз: числа примерные, и насколько — зависит от своей
    # Гильдии разведчиков и от чужой Тайной службы (см. game/intel.py).
    from game import intel
    army = await db.get_army(target["vk_id"])
    spread = intel.spread_of(await intel.viewer_intel(player["vk_id"]),
                             await intel.target_deception(target["vk_id"]))
    # Жребий доклада один на час и на цель — без смотрящего, чтобы оценку
    # нельзя было усреднить ни открытиями экрана, ни десятком своих же
    # разведчиков из братчины.
    approx = intel.approx_total(sum(army.values()), spread,
                                rng=intel.report_rng("city", target["vk_id"])) \
        if sum(army.values()) else 0
    nation = NATIONS.get(target["nation"], {})
    wealth = sum(target.get(k, 0) for k in ("gold", "wood", "grain", "stone", "iron"))
    tier = "богато" if wealth >= 6000 else ("средне" if wealth >= 1500 else "бедно")
    rel_line = ""
    if rel == "war":
        rel_line = "\n🔥 Война с братчиной «{}» — атака усилена на +{}%!".format(clan_name, round((config.WAR_ATTACK_BONUS - 1) * 100))
    # Донесение — живой оценкой, а точность несёт короткое слово в скобках.
    seen = "{} ({})".format(intel.living_total(approx, spread),
                            intel.intel_note(spread)) if approx else "не видно"
    text = (
        "🏰 «{}» ({},{})\n"
        "👑 {}, племя «{}»{}\n"
        "⚔ Войско на глаз: {}\n"
        "💰 Амбары: {} (оценка)"
    ).format(target["city_name"], x, y, target["name"], nation.get("title", "народ"), rel_line, seen, tier)
    text += "\n" + "\n".join(await _wall_block(target["vk_id"]))
    kb = Keyboard()
    # Таймер осады чужого города: своя осада тут же снимается, чужая — дело
    # соседей (деблокада). Свой город под осадой — отдельная карточка выше.
    if siege:
        now = int(time.time())
        left = fmt_duration(max(0, siege["ends_at"] - now))
        text += "\n⏳ Город осаждён: ещё {} · припасы осаждающих {}%".format(left, siege["supplies"])
    text += "\n\nВыбери действие:"
    if siege:
        kb.row().add(Text("🕊 Деблокада {} {}".format(x, y)))
        kb.row().add(Text("🕊 Деблокада всей армией {} {}".format(x, y)))
    kb.row().add(Text("⚔ Атаковать {} {}".format(x, y)))
    kb.row().add(Text("👁 Разведать {} {}".format(x, y)))
    kb.row().add(Text("🛡 Подмога {} {}".format(x, y)))
    kb.row().add(Text("Назад"))
    if siege and int(siege["attacker_vk_id"]) == int(player["vk_id"]):
        kb.row().add(Text("🏳 Снять осаду {} {}".format(x, y)))
    await message.answer(text, keyboard=kb.get_json())
    vp = _menu_map_viewport(player)
    await db.set_menu(player["vk_id"], "city:{}:{}{}".format(x, y, ":map={}:{}".format(*vp) if vp else ""))


async def show_attack_planner(message, player, x, y):
    # Лагерь ватаги в точке — открываем карточку лагеря вместо планировщика атаки на город.
    camp = await db.get_camp_at(int(x), int(y))
    if camp:
        await show_camp_card(message, player, x, y)
        return
    target = await db.get_city_at(int(x), int(y))
    if not target:
        await message.answer("Там глушь — некого атаковать.")
        return
    rel, _ = await _clan_relation(player, target)
    if rel in ("same", "alliance"):
        # Дружественная цель: планировщик атаки не открываем — сразу мирная карточка.
        await show_city_card(message, player, x, y)
        return
    war_hint = ""
    if rel == "war":
        war_hint = "\n🔥 Война с братчиной: сила атаки ×{}".format(config.WAR_ATTACK_BONUS)
    army = await db.get_army(player["vk_id"])
    army_line = "⚔ Доступно войска: {}".format(fmt_army(army)) if any(army.values()) else "⚠ Доступного войска нет — всё в походах и гарнизонах."
    text = (
        "⚔ Цель: «{}» ({},{}){}\n"
        "{}\n"
        "Выбери вид похода:\n"
        "• ⚔ Поход — обычная атака (20% добычи)\n"
        "• 💰 Грабёж — до 50% казны, не чаще 2 раз в день\n"
        "• ⛓ Захват рабов — до 30% жителей в полон (золото по возвращении)\n"
        "📦 Добычу увозит рать: пехотинец несёт 10, конный 20, обозник 120 — "
        "больше обозников, больше увезёшь.\n"
        "После выбора вида укажешь состав: «поход {} {} пехота 10 обозники 2» или всей армией."
    ).format(target["city_name"], x, y, war_hint, army_line, x, y)
    kb = Keyboard()
    kb.row().add(Text("⚔ Поход {} {}".format(x, y)))
    kb.row().add(Text("💰 Грабёж {} {}".format(x, y)))
    kb.row().add(Text("⛓ Рабы {} {}".format(x, y)))
    kb.row().add(Text("👁 Разведать {} {}".format(x, y)))
    kb.row().add(Text("Назад"))
    await message.answer(text, keyboard=kb.get_json())
    vp = _menu_map_viewport(player)
    await db.set_menu(player["vk_id"], "attackplan:{}:{}{}".format(x, y, ":map={}:{}".format(*vp) if vp else ""))


async def show_attack_compose(message, player, x, y, kind):
    target = await db.get_city_at(int(x), int(y))
    if not target:
        await message.answer("Там глушь — некого атаковать.")
        return
    rel, _ = await _clan_relation(player, target)
    if rel in ("same", "alliance") and kind != "reinforce":
        await message.answer("🤝 Это городище своей или союзной братчины — поход с мечом не собирают. Доступна только 🛡 подмога: «подмога {} {}».".format(x, y))
        return
    emoji, title, cmd = KIND_LABELS.get(kind, KIND_LABELS["attack"])
    army = await db.get_army(player["vk_id"])
    army_line = "⚔ Доступно войска: {}".format(fmt_army(army)) if any(army.values()) else "⚠ Доступного войска нет — всё в походах и гарнизонах."
    kb = Keyboard()
    kb.row().add(Text("{} {} всей армией {} {}".format(emoji, cmd.capitalize(), x, y)))
    kb.row().add(Text("Назад"))
    await message.answer(
        "{} {} «{}» ({},{})\n{}\n\nСостав текстом:\n«{} {} {} пехота 10 обозники 2»\nили кнопкой «всей армией».".format(
            emoji, title, target["city_name"], x, y, army_line, cmd, x, y),
        keyboard=kb.get_json())
    vp = _menu_map_viewport(player)
    await db.set_menu(player["vk_id"], "attackcompose:{}:{}:{}{}".format(x, y, kind, ":map={}:{}".format(*vp) if vp else ""))


async def show_reinforce_compose(message, player, x, y):
    target = await db.get_city_at(int(x), int(y))
    if not target:
        await message.answer("Там никого нет.")
        return
    army = await db.get_army(player["vk_id"])
    army_line = "⚔ Доступно войска: {}".format(fmt_army(army)) if any(army.values()) else "⚠ Доступного войска нет — всё в походах и гарнизонах."
    kb = Keyboard()
    kb.row().add(Text("🛡 Подмога всей армией {} {}".format(x, y)))
    kb.row().add(Text("Назад"))
    await message.answer(
        "🛡 Подмога «{}» ({},{})\n{}\nСостав: «подмога {} {} пехота 10 обозники 2»\nили всей армией:".format(
            target["city_name"], x, y, army_line, x, y),
        keyboard=kb.get_json())
    vp = _menu_map_viewport(player)
    await db.set_menu(player["vk_id"], "reinforce:{}:{}{}".format(x, y, ":map={}:{}".format(*vp) if vp else ""))


async def try_reinforce(message, player, x, y, full=False, selected=None):
    target = await db.get_city_at(int(x), int(y))
    if not target:
        await message.answer("Там никого нет — гарнизону нечего охранять.")
        return
    if int(target["vk_id"]) == int(player["vk_id"]):
        await message.answer("Это твой собственный город.")
        return
    rel, cname = await _clan_relation(player, target)
    if rel == "war":
        await message.answer("🔥 С «{}» война — подмогу врагам не отправляют.".format(cname))
        return
    if selected is None and not full:
        await show_reinforce_compose(message, player, x, y)
        return
    army = await db.get_army(player["vk_id"])
    sent = dict(army) if full else select_army(army, selected or {}, True)
    if not sent:
        await message.answer("Нет войска для подмоги.")
        return
    await try_attack(message, player, x, y, requested=sent, march_kind="reinforce")


async def try_spy(message, player, x, y):
    target = await db.get_city_at(int(x), int(y))
    if target:
        rel, _ = await _clan_relation(player, target)
        if rel in ("same", "alliance"):
            await message.answer("🤝 Лазутчиков к своим не посылают — зайди с 🛡 подмогой или спроси напрямую.")
            return
    levels = await db.get_levels(player["vk_id"])
    if levels.get("spy_guild", {}).get("level", 0) < 1:
        await message.answer("Некого послать: построй Гильдию лазутчиков.")
        return
    if await db.get_spy_mission(player["vk_id"]):
        await message.answer("Лазутчики уже в поле.")
        return
    dist = worldmap.distance(player["map_x"], player["map_y"], x, y)
    dur = worldmap.travel_seconds(player["map_x"], player["map_y"], x, y, 30, 60)
    dur = max(30, int(dur * spy_speed_mult(levels.get("spy_guild", {}).get("level", 0))))
    await db.start_spy_mission(player["vk_id"], x, y, int(time.time()) + dur)
    await message.answer("🕵 Лазутчики отправлены к ({},{}), вернутся через {}.".format(x, y, fmt_duration(dur)))


async def lift_siege(message, player, x, y):
    target = await db.get_city_at(int(x), int(y))
    siege = await db.get_siege_for_target(target["vk_id"]) if target else None
    if not siege or int(siege["attacker_vk_id"]) != int(player["vk_id"]):
        await message.answer("Активной осады, которую можно снять, нет.")
        return
    await db.update_siege(siege["id"], status="cancelled")
    for slot, count in siege["army"].items():
        if count:
            await db.add_army(player["vk_id"], slot, count)
    await notify(target["vk_id"], "🕊 Осадное кольцо снято: неприятельская рать отступила.")
    await message.answer("🏳 Осада снята. Рать возвращается домой.")