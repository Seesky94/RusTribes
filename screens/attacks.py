"""Походы: атака, подмога и шпионаж."""

import time

from vkbottle import Keyboard, Text

import config
import db
from game import worldmap
from game.nations import NATIONS
from game.buildings import spy_speed_mult
from game.textfmt import headed
from game.units import UNIT_BY_CODE
from screens.common import (
    _as_dict, army_lines, fmt_duration, measures, split_army_local,
)
from screens.map import _menu_map_viewport
from screens.expeditions import select_army
from screens.camp import show_camp_card

KIND_LABELS = {
    "attack": ("⚔", "Поход", "поход"),
    "raid": ("⚡", "Налёт", "налёт"),
    "rob": ("💰", "Грабёж", "грабёж"),
    "slaves": ("⛓", "Захват рабов", "рабы"),
    "reinforce": ("🛡", "Подмога", "подмога"),
}

# Виды похода, которыми можно прийти к крепости: штурм и подмога. Грабить у
# крепости нечего — казну выносят походом, а полона там не бывает.
KEEP_MARCH_KINDS = ("attack", "reinforce")


async def keep_relation(player, keep) -> str | None:
    """Своя ли эта крепость и что между братчинами: «mine», «alliance», «war»."""
    keep = dict(keep)
    clan = await db.get_member_clan(player["vk_id"])
    if not clan:
        return None
    if int(clan["id"]) == int(keep["clan_id"]):
        return "mine"
    rel = await db.get_diplomacy(int(clan["id"]), int(keep["clan_id"]))
    return rel["kind"] if rel else None


async def _keep_target(player, x, y):
    """Крепость на клетке и её отношение к игроку: (крепость, статус)."""
    keep = await db.get_keep_at(int(x), int(y))
    if not keep:
        return None, None
    keep = dict(keep)
    return keep, await keep_relation(player, keep)


def keep_label(keep) -> str:
    """Как называть цель в вести о походе."""
    return "крепость «{}»".format(keep["name"])


async def try_attack(message, player, x, y, requested=None, march_kind="attack", full=False):
    # Сначала проверяем город, затем лагерь ватаги в этой точке, затем —
    # крепость братчины: у неё свой бой, но поход идёт обычным маршем.
    from screens.camp import try_destroy_camp
    camp = await db.get_camp_at(int(x), int(y))
    if camp:
        await try_destroy_camp(message, player, x, y, requested=requested, full=full)
        return
    target = await db.get_city_at(int(x), int(y))
    keep = None
    if not target:
        keep, keep_rel = await _keep_target(player, x, y)
        if not keep:
            await message.answer("Там глушь — некого атаковать.")
            return
        if march_kind not in KEEP_MARCH_KINDS:
            await message.answer("{} Крепость берут походом: грабежом и полоном её не взять."
                                 .format(worldmap.KEEP_MARK))
            return
        if march_kind == "attack" and keep_rel in ("mine", "alliance"):
            if keep_rel == "mine":
                await message.answer("🛡 Это крепость твоей братчины.")
            else:
                await message.answer("🤝 Крепость союзной братчины «{}». На союзников не нападают."
                                     .format(keep.get("clan_name") or "без имени"))
            return
    if target and int(target["vk_id"]) == int(player["vk_id"]):
        await message.answer("Себя пугать походом?")
        return
    # Мирные цели: своя братчина и союзники неприкосновены.
    # Подмога (kind="reinforce") для союзников разрешена — это не бой.
    rel, _name = await _clan_relation(player, target) if target else (None, None)
    if target and rel in ("same", "alliance") and march_kind != "reinforce":
        if rel == "same":
            await message.answer("🛡 Это городище твоей братчины.")
        else:
            await message.answer("🤝 «{}» — союзная братчина. На союзников не нападают.".format(_name))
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
    # Заявка на войско: два нажатия подряд не должны вывести одну рать дважды.
    if not await db.take_army(player["vk_id"], sent):
        await message.answer("Войско уже ушло — попробуй ещё раз.")
        return
    tx = int(keep["x"]) if keep else int(target["map_x"])
    ty = int(keep["y"]) if keep else int(target["map_y"])
    dist = worldmap.distance(player["map_x"], player["map_y"], tx, ty)
    # «Свиток быстрых ног» ускоряет и боевые марши, а не только разведку.
    from game import march
    dur = worldmap.travel_seconds(player["map_x"], player["map_y"], tx, ty,
                                  config.MARCH_BASE_ATTACK, config.MARCH_PER_DIST_ATTACK,
                                  speed_mult=await march.speed_mult(player["vk_id"]),
                                  army=sent)
    try:
        m = await db.start_march(player["vk_id"], tx, ty, sent, int(time.time()) + dur,
                                 kind=march_kind,
                                 target_kind="keep" if keep else "",
                                 target_id=int(keep["clan_id"]) if keep else 0)
    except Exception:
        for slot, cnt in sent.items():
            await db.add_army(player["vk_id"], slot, cnt)
        await message.answer("Не удалось отправить поход: войско сохранено.")
        return
    # Именные витязи уходят только в PvP-походы (атака, грабёж, рабы, подмога).
    if march_kind in ("attack", "rob", "slaves", "reinforce"):
        from game.heroes import heroes_for_army
        codes = heroes_for_army(await db.get_heroes(player["vk_id"]), sent)
        if codes:
            await db.bind_heroes(player["vk_id"], "march:{}".format(m["id"]), codes)
    if march_kind in ("rob", "slaves"):
        await db.log_raid(player["vk_id"], target["vk_id"], x, y)
    # Стена у цели — одной подписью: игрок видит, что цель прикрыта, и сам
    # решает, чем идти. Что даёт стена и чем её ломать, в вести не разжёвываем.
    wall_note = ""
    if keep:
        from game.keep import keep_facts
        facts = keep_facts(keep, await db.get_keep_built(int(keep["clan_id"])))
        if facts["wall"]:
            from game.wall import scout_line
            wall_note = "\n" + scout_line(facts["wall"])
    elif march_kind in ("attack", "slaves"):
        target_levels = await db.get_levels(target["vk_id"])
        wall_level = target_levels.get("chastokol", {}).get("level", 0)
        if wall_level:
            from game.wall import wall_title
            wall_note = "\n🏰 У цели {}.".format(wall_title(wall_level))
    emoji, title, _ = KIND_LABELS.get(march_kind, KIND_LABELS["attack"])
    await message.answer("{} {} на {} выступил. Путь {}.{}{}".format(
        emoji, title, keep_label(keep) if keep else "«{}»".format(target["city_name"]),
        fmt_duration(dur), wall_note,
        "\n" + headed("Состав:", army_lines(sent)) if sent else ""))
    if keep and march_kind == "attack":
        # Братчина видит рать заранее — как город видит чужой поход (game/meet).
        from game.keep_war import warn_assault
        await warn_assault(m, keep, sent)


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


async def _defense_block(player, vk_id, x, y, own=False) -> list:
    """Итоговая оборона города: сколько воинов и какая мощь — с чужой подмогой.

    Считает тем же числом, что и настоящий бой за город: своё войско плюс все
    стоящие гарнизоны, с науками, реликвиями, знаменем, Двором волхвов,
    витязями и стенами владельца (game.raids.city_defense). Без этой строки
    игрок видел только своё войско и не знал, что подмога тоже держит удар.

    own=True — своя оборона и свои числа. Чужая (город союзника или братчины)
    идёт живой оценкой: точных чисел о чужом городе в игре нет нигде
    (game/intel.py), и обороны это касается так же, как состава рати.
    """
    from game.raids import city_defense
    d = await city_defense(int(vk_id), int(x), int(y))
    if d["warriors"] <= 0:
        return ["🛡 Оборона: пусто — в городе нет войска."]
    if own:
        # Одна мера — одна строка: воины в заголовке, мощь и подмога под ним.
        return measures("🛡 Оборона: {} воинов".format(d["warriors"]),
                        [("мощь", d["power"]),
                         ("своё войско", d["own_warriors"]),
                         ("подмога", d["help_warriors"])])
    # Чужая оборона — оценкой, как и чужое войско. Множитель доклада один на
    # всю строку: войско, подмога и мощь не должны расходиться между собой
    # (один наблюдатель — одна ошибка, game/intel.py).
    from game import intel
    spread = intel.spread_of(await intel.viewer_intel(player["vk_id"]),
                             await intel.target_deception(vk_id))
    k = intel.skew(spread, intel.report_rng("city", vk_id))

    def guess(count):
        return intel.living_number(intel.approx_count(count, k, spread), spread)

    return measures(
        "🛡 Оборона: {} ({})".format(
            intel.living_total(intel.approx_count(d["warriors"], k, spread), spread),
            intel.intel_note(spread)),
        [("мощь", guess(d["power"])),
         ("своё войско", guess(d["own_warriors"])),
         ("подмога", guess(d["help_warriors"]))])


async def _wall_block(vk_id, glance=False) -> list:
    """Стена города одной строкой: уровень и название.

    Стена видна заранее — до похода, а не под ней. Но перки уровня игроку не
    разжёвывают: это факт о цели («🏰 Стена ур. 10 «Каменная стена»»), а что
    стена даёт в бою, видно в самом бою.

    glance=True — чужой город: стену называют так, как её видит дозор, —
    живой оценкой прочности («на вид могучая»), без чисел. Свою стену
    оценивать нечего, её и без того знаешь.
    """
    from game.wall import scout_line, wall_title
    vk_id = int(vk_id)
    levels = await db.get_levels(vk_id)
    level = levels.get("chastokol", {}).get("level", 0)
    if level <= 0:
        return ["🏰 Стены у города нет."]
    if glance:
        return [scout_line(level, await db.get_sciences(vk_id))]
    return ["🏰 {}".format(wall_title(level))]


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
            lines.append(headed("🛡 Твой гарнизон здесь:", army_lines(army) or ["—"]))
            continue
        who = _as_dict(await db.get_player(owner))
        lines.append(headed("🛡 Стоит подмога от «{}»:".format(
            (who or {}).get("name") or "Кто-то"), army_lines(army) or ["—"]))
    for owner, army in sorted(coming.items()):
        who = _as_dict(await db.get_player(owner))
        name = (who or {}).get("name") or "Кто-то"
        # Откуда вышла рать: назовём город отправителя, чтобы было понятно,
        # откуда именно придёт подмога.
        origin = ""
        if who and who.get("map_x") is not None:
            home = _as_dict(await db.get_city_at(int(who["map_x"]), int(who["map_y"])))
            if home:
                origin = " (из «{}»)".format(home["city_name"])
        left = ("прибудет через {}".format(fmt_duration(max(0, (eta.get(owner) or now) - now)))
                if eta.get(owner) else "срок неизвестен")
        if owner == me:
            head = "🛡 Твоя подмога в пути"
        else:
            head = "🛡 Идёт подмога от «{}»".format(name)
        lines.append(headed("{}{}:".format(head, origin), army_lines(army) or ["—"]))
        lines.append("   " + left)
    return lines, bool(standing.get(me))


async def _show_friendly_card(message, player, target, x, y, rel, clan_name,
                               own=False):
    """Карточка своего/союзного города: оборона, подмога и мир вместо атак.

    own=True — это карточка собственного города игрока. Иначе — город
    братчины или союзника.
    """
    kb = Keyboard()
    defense_lines = await _defense_block(player, target["vk_id"], x, y, own=own)
    # Вся подмога у этого города: чужая и своя, стоящая и идущая. Свою рать
    # тут же можно отозвать домой — не только на экране Армии, но и там,
    # куда игрок естественно смотрит.
    help_lines, own_garrison = await _city_help_block(player, x, y)
    if own:
        head = "🏰 «{}» ({},{}) — твой город.".format(target["city_name"], x, y)
        sub = "Здесь стоит твоё войско."
    elif rel == "alliance":
        head = "🤝 «{}» ({},{}) — городище союзной братчины «{}».".format(
            target["city_name"], x, y, clan_name or "союзник")
        sub = "С союзниками не воюют."
    else:
        head = "🏰 «{}» ({},{}) — это городище твоей братчины.".format(target["city_name"], x, y)
        sub = "Своим не воюют и в полон не берут."
    lines = list(defense_lines)
    lines.extend(await _wall_block(target["vk_id"]))
    lines.extend(help_lines)
    if lines:
        sub += "\n" + "\n".join(lines)
    kb.row().add(Text("🛡 Подмога {} {}".format(x, y)))
    if not own:
        # Караван к соседу: груз несут обозники, при них можно послать охрану.
        kb.row().add(Text("📦 Караван {} {}".format(x, y)))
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
    rel, clan_name = await _clan_relation(player, target)
    if is_own:
        # Свой город: оборона вместе с чужой подмогой.
        await _show_friendly_card(message, player, target, x, y, "same", clan_name,
                                  own=True)
        return
    if rel in ("same", "alliance"):
        # Дружественная карточка: вместо атакующих кнопок — оборона и подмога.
        # Разведывать своих не даём.
        await _show_friendly_card(message, player, target, x, y, rel, clan_name)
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
    text += "\n" + "\n".join(await _wall_block(target["vk_id"], glance=True))
    kb = Keyboard()
    text += "\n\nВыбери действие:"
    kb.row().add(Text("⚔ Атаковать {} {}".format(x, y)))
    kb.row().add(Text("👁 Разведать {} {}".format(x, y)))
    kb.row().add(Text("🛡 Подмога {} {}".format(x, y)))
    kb.row().add(Text("📦 Караван {} {}".format(x, y)))
    kb.row().add(Text("Назад"))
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
        keep, keep_rel = await _keep_target(player, x, y)
        if not keep:
            await message.answer("Там глушь — некого атаковать.")
            return
        await show_keep_plan(message, player, keep, keep_rel)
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
    army_line = headed("⚔ Доступно войска:", army_lines(army)) if any(army.values()) else "⚠ Доступного войска нет — всё в походах и гарнизонах."
    text = (
        "⚔ Цель: «{}» ({},{}){}\n"
        "{}\n"
        "Выбери вид похода:\n"
        "• ⚔ Поход — обычная атака (20% добычи)\n"
        "• 💰 Грабёж — до 50% казны, не чаще 2 раз в день\n"
        "• ⛓ Захват рабов — до 30% жителей в полон (золото по возвращении)\n"
        "📦 Добычу увозит рать: обозник несёт 120, конный 20, пеший 10.\n"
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


async def show_keep_plan(message, player, keep, rel):
    """Поход на крепость: вид похода у неё один — штурм, и он же несёт таран."""
    if rel == "mine":
        await message.answer("🛡 Это крепость твоей братчины — атаковать её нечего.")
        return
    if rel == "alliance":
        await message.answer("🤝 Крепость союзной братчины «{}» — на союзников не нападают."
                             .format(keep.get("clan_name") or "без имени"))
        return
    from game.keep import keep_facts
    from game.wall import scout_line
    x, y = int(keep["x"]), int(keep["y"])
    facts = keep_facts(keep, await db.get_keep_built(int(keep["clan_id"])))
    army = await db.get_army(player["vk_id"])
    army_line = headed("⚔ Доступно войска:", army_lines(army)) if any(army.values()) \
        else "⚠ Доступного войска нет — всё в походах и гарнизонах."
    lines = ["⚔ Цель: {} братчины «{}» ({},{})".format(
        keep_label(keep), keep.get("clan_name") or "без имени", x, y)]
    if facts["wall"]:
        lines.append(scout_line(facts["wall"]))
    lines.append(army_line)
    lines.append("")
    lines.append("Выбери вид похода:")
    lines.append("• ⚔ Поход — штурм крепости: с ним идут обоз и таран")
    lines.append("📦 Добычу увозит обоз: обозник несёт 120, конный 20, пеший 10.")
    lines.append("После выбора укажешь состав: «поход {} {} пехота 10 обозники 2» или всей армией."
                 .format(x, y))
    kb = Keyboard()
    kb.row().add(Text("⚔ Поход {} {}".format(x, y)))
    kb.row().add(Text("👁 Разведать {} {}".format(x, y)))
    kb.row().add(Text("Назад"))
    await message.answer("\n".join(lines), keyboard=kb.get_json())
    vp = _menu_map_viewport(player)
    await db.set_menu(player["vk_id"], "attackplan:{}:{}{}".format(
        x, y, ":map={}:{}".format(*vp) if vp else ""))


async def show_attack_compose(message, player, x, y, kind):
    target = await db.get_city_at(int(x), int(y))
    keep = None
    if not target:
        keep, keep_rel = await _keep_target(player, x, y)
        if not keep:
            await message.answer("Там глушь — некого атаковать.")
            return
        if kind not in KEEP_MARCH_KINDS:
            await message.answer("{} Крепость берут походом: грабежом и полоном её не взять."
                                 .format(worldmap.KEEP_MARK))
            return
        if kind == "attack" and keep_rel in ("mine", "alliance"):
            await message.answer("🤝 Это крепость своей или союзной братчины — поход с мечом не собирают.")
            return
    else:
        rel, _ = await _clan_relation(player, target)
        if rel in ("same", "alliance") and kind != "reinforce":
            await message.answer("🤝 Это городище своей или союзной братчины — поход с мечом не собирают.")
            return
    emoji, title, cmd = KIND_LABELS.get(kind, KIND_LABELS["attack"])
    army = await db.get_army(player["vk_id"])
    army_line = headed("⚔ Доступно войска:", army_lines(army)) if any(army.values()) else "⚠ Доступного войска нет — всё в походах и гарнизонах."
    kb = Keyboard()
    kb.row().add(Text("{} {} всей армией {} {}".format(emoji, cmd.capitalize(), x, y)))
    kb.row().add(Text("Назад"))
    await message.answer(
        "{} {} {} ({},{})\n{}\n\nСостав текстом:\n«{} {} {} пехота 10 обозники 2»".format(
            emoji, title, keep_label(keep) if keep else "«{}»".format(target["city_name"]),
            x, y, army_line, cmd, x, y),
        keyboard=kb.get_json())
    vp = _menu_map_viewport(player)
    await db.set_menu(player["vk_id"], "attackcompose:{}:{}:{}{}".format(x, y, kind, ":map={}:{}".format(*vp) if vp else ""))


async def show_reinforce_compose(message, player, x, y):
    target = await db.get_city_at(int(x), int(y))
    keep = None if target else await db.get_keep_at(int(x), int(y))
    if not target and not keep:
        await message.answer("Там никого нет.")
        return
    where = "«{}»".format(target["city_name"]) if target else keep_label(keep)
    army = await db.get_army(player["vk_id"])
    army_line = headed("⚔ Доступно войска:", army_lines(army)) if any(army.values()) else "⚠ Доступного войска нет — всё в походах и гарнизонах."
    kb = Keyboard()
    kb.row().add(Text("🛡 Подмога всей армией {} {}".format(x, y)))
    kb.row().add(Text("Назад"))
    await message.answer(
        "🛡 Подмога {} ({},{})\n{}\nСостав: «подмога {} {} пехота 10 обозники 2»\nили всей армией:".format(
            where, x, y, army_line, x, y),
        keyboard=kb.get_json())
    vp = _menu_map_viewport(player)
    await db.set_menu(player["vk_id"], "reinforce:{}:{}{}".format(x, y, ":map={}:{}".format(*vp) if vp else ""))


async def try_reinforce(message, player, x, y, full=False, selected=None):
    target = await db.get_city_at(int(x), int(y))
    if not target:
        keep, keep_rel = await _keep_target(player, x, y)
        if not keep:
            await message.answer("Там никого нет — гарнизону нечего охранять.")
            return
        if keep_rel == "war":
            await message.answer("🔥 С братчиной «{}» война — подмогу врагам не отправляют."
                                 .format(keep.get("clan_name") or "без имени"))
            return
    else:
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