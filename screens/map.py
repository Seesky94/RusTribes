"""Экраны карты, курганов и навигация «назад» по карте."""

import time
from math import ceil

from vkbottle import Keyboard, Text

import db
from game.buildings import city_storage_cap
from game.kurgans import TIERS, carry_capacity, recommend_expedition_army
from game.textfmt import headed, warriors
from game.units import UNIT_BY_CODE
from screens.common import army_lines, split_army_local
from screens.expeditions import select_army


def _march_cell(march, home, now):
    """Клетка, где идёт своя рать: точка пути по времени выхода и сроку прихода.

    Тем же счётом, что у чужой рати в «Походах» (game.scouting.position_of):
    рать видна там, где она шагает, а не только по прибытии. У обратного
    похода времени выхода нет (created_at = 0), а у общего похода дружина
    выходит из крепости: их место на карте не угадываем — о них говорит
    строка под картой, без выдуманной клетки.
    """
    if march.get("kind") in ("return", "campaign_out"):
        return None
    if not int(march.get("created_at") or 0):
        return None
    from game.scouting import position_of
    return position_of(dict(march, from_x=home[0], from_y=home[1]), now)


def _march_watch_lines(marches, home, now) -> list:
    """Строки о своих ратях в пути: куда идут, где сейчас и когда придут."""
    from game.military import march_type as _mt
    from screens.common import fmt_duration

    lines = []
    for m in marches:
        left = fmt_duration(max(0, int(m["ready_at"]) - now))
        x, y = m.get("x", "?"), m.get("y", "?")
        if m.get("kind") == "return":
            lines.append("🏠 Рать идёт домой из ({}, {}) — осталось {}".format(x, y, left))
            continue
        cell = _march_cell(m, home, now)
        where = ", рать у ({}, {})".format(*cell) if cell else ""
        lines.append("🚩 {} ({}, {}){} — придёт через {}".format(
            _mt(m.get("kind")).title, x, y, where, left))
    return lines


async def send_map(message, player, cx=None, cy=None):
    from game.worldmap import (
        MARCH_MARK, biome_name, biome_square, frame_bounds, render_viewport,
    )
    from game.archkurgan import ARCHKURGAN_X, ARCHKURGAN_Y
    px = player.get('map_x')
    py = player.get('map_y')
    x0 = int(cx if cx is not None else (px if px is not None else 100))
    y0 = int(cy if cy is not None else (py if py is not None else 100))
    bx0, by0, bx1, by1 = frame_bounds(x0, y0)
    foreign = [c for c in await db.get_cities_in_area(bx0, by0, bx1, by1) if int(c['vk_id']) != int(player['vk_id'])]
    await db.cleanup_estates_in_area(bx0, by0, bx1, by1)
    estates = await db.get_estates_in_area(bx0, by0, bx1, by1)
    camps = await db.get_camps_in_area(bx0, by0, bx1, by1)
    sites = await db.get_sites_in_area(bx0, by0, bx1, by1)
    discoveries = await db.get_discoveries(player['vk_id'])
    my_x = px if px is not None else 100
    my_y = py if py is not None else 100

    cities = {(c['map_x'], c['map_y']): True for c in foreign}
    for ai in await db.get_all_ai_cities():
        cities[(ai['map_x'], ai['map_y'])] = True
    kurgans = {(d['x'], d['y']): True for d in discoveries if bx0 <= d['x'] <= bx1 and by0 <= d['y'] <= by1}
    # Соляной промысел помечен на карте особо: его видно всем, и за него дерутся.
    from game.estates import TYPE_BY_CODE as _ETYPES
    estate_marks = {}
    for e in estates:
        if not (bx0 <= e['x'] <= bx1 and by0 <= e['y'] <= by1):
            continue
        _typ = _ETYPES.get(e.get('type'))
        estate_marks[(e['x'], e['y'])] = '🧂' if (_typ and _typ.resource == 'silver') else True
    camp_marks = {(c['x'], c['y']): True for c in camps}
    from game.sites import site_type as _site_type
    site_marks = {(s['x'], s['y']): _site_type(s['kind']).icon for s in sites}
    # Крепости братчин видны на карте всем: рядом со знаком стоит имя братчины,
    # а по кнопке открывается карточка — и своя, и чужая.
    all_keeps = await db.get_all_keeps()
    keeps = {(k['x'], k['y']): True for k in all_keeps
             if bx0 <= k['x'] <= bx1 and by0 <= k['y'] <= by1}
    arch_xy = (ARCHKURGAN_X, ARCHKURGAN_Y) if bx0 <= ARCHKURGAN_X <= bx1 and by0 <= ARCHKURGAN_Y <= by1 else None
    # Своя рать в пути видна на самом поле: точка хода считается по времени
    # выхода и сроку прихода.
    now = int(time.time())
    my_marches = [m for m in await db.get_marches(player["vk_id"])
                  if int(m.get("ready_at") or 0) > now]
    armies = {}
    for m in my_marches:
        cell = _march_cell(m, (my_x, my_y), now)
        if cell and bx0 <= cell[0] <= bx1 and by0 <= cell[1] <= by1:
            armies[cell] = MARCH_MARK
    viewport = render_viewport(bx0 + 5, by0 + 5, cities, home_xy=(my_x, my_y), kurgans=kurgans, estates=estate_marks, camps=camp_marks, sites=site_marks, archkurgan_xy=arch_xy, keeps=keeps, armies=armies)
    visible_discoveries = [d for d in discoveries if bx0 <= d['x'] <= bx1 and by0 <= d['y'] <= by1]
    visible_estates = [e for e in estates if bx0 <= e['x'] <= bx1 and by0 <= e['y'] <= by1]
    area_keeps = await db.get_keeps_in_area(bx0, by0, bx1, by1)
    kb = kb_map_keyboard(foreign, visible_discoveries, visible_estates, camps, show_archkurgan=arch_xy is not None,
                         keeps=area_keeps, sites=sites)
    # Прыжок по клеткам подсказан на самой карте: стрелки листают по одному
    # кадру, а в дальний край мира так не дойти.
    header = '🗺 Карта мира — участок {}–{} × {}–{}\nПрыжок к другому участку: «карта 5 5».\n'.format(bx0, bx1, by0, by1)

    coords = '📍 Центр: ({};{})\n🌍 Биом: {} {}\n\n'.format(my_x, my_y, biome_name(my_y), biome_square(my_y))
    # Под картой — что делают свои рати в пути: по ней видно, куда и когда они
    # придут, а не только то, что войско «куда-то ушло».
    watch = _march_watch_lines(my_marches, (my_x, my_y), now)
    note = "\n".join(watch) + "\n\n" if watch else ""
    await message.answer(header + coords + note + viewport, keyboard=kb)
    await db.set_menu(player["vk_id"], 'map:{}:{}'.format(bx0, by0))


# Лимит VK на клавиатуру: 10 строк, 5 кнопок в строке, 40 кнопок всего.
VK_ROWS_MAX = 10


def kb_map_keyboard(foreign, kurgans, estates, camps=None, show_archkurgan=False,
                    keeps=None, sites=None):
    # Курганы не добавляем кнопками: они видны на самом поле карты, а полный
    # список — под кнопкой «⛏ Курганы». Это экономит драгоценные строки
    # клавиатуры (у VK лимит) под города, владения и лагеря.
    from game.worldmap import KEEP_MARK

    kb = Keyboard()
    kb.row().add(Text("⬅")).add(Text("⬆")).add(Text("➡"))
    kb.row().add(Text("⬇")).add(Text("🏠 домой"))
    kb.row().add(Text("🔍 Исследовать")).add(Text("⛏ Курганы")).add(Text("🗺 Походы"))
    if show_archkurgan:
        kb.row().add(Text("💀 Архикурган"))
    labels = []
    for row in foreign or []:
        x, y = row.get("map_x"), row.get("map_y")
        if x is not None and y is not None:
            name = (row.get("city_name") or "Город")[:16]
            labels.append("🏰 {} ({};{})".format(name, x, y))
    for row in estates or []:
        from game.estates import TYPE_BY_CODE
        typ = TYPE_BY_CODE.get(row.get("type"))
        # Уровень владения игрокам не показываем — их отличает только добыча.
        labels.append("🏞 {} {} {}".format(
            typ.title if typ else "Владение", row["x"], row["y"]))
    for row in camps or []:
        labels.append("🔥 Лагерь {} {}".format(row["x"], row["y"]))
    from game.sites import site_type as _site_type
    for row in (sites or [])[:3]:
        typ = _site_type(row.get("kind"))
        labels.append("{} {} {} {}".format(
            typ.icon, typ.title, row["x"], row["y"]))
    for k in keeps or []:
        # Крепость стоит на карте под своим именем — и своя, и чужая. Ступень
        # («На Заставу», «В Острог») зовётся только в меню братчины: на карте
        # она говорит о крепости меньше, чем её имя.
        labels.append("{} {} ({};{})".format(
            KEEP_MARK, (k["name"] or "Крепость")[:16], k["x"], k["y"]))
    # VK принимает не больше 10 строк (ещё 5 кнопок в строке и 40 всего):
    # в плотном кадре подписи объектов не влезают, а клавиатура сверх лимита
    # не доходит до игрока вовсе. Строка навигации остаётся всегда — под неё
    # оставлено место, а сами точки видны на поле карты.
    room = VK_ROWS_MAX - len(kb.buttons) - 1
    for label in labels[:max(0, room)]:
        kb.row().add(Text(label))
    kb.row().add(Text("🏠 Главная")).add(Text("Назад"))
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
    # Потолок выноса из кургана — настоящие амбары города, со «Житницей».
    learned = await db.get_sciences(player["vk_id"])
    storage = city_storage_cap(levels, learned)
    rec = recommend_expedition_army(army, tier, storage)
    rec_txt = ", ".join("{} ×{}".format(UNIT_BY_CODE[k].title, v) for k, v in rec.items()) if rec else "нет доступного войска"
    carry = carry_capacity(rec, learned=learned)
    text = ["⛏ {} ({},{})".format(tier.title, x, y), tier.desc, "🛡 Охрана: у холма сидят дикие люди.", "Минимум воинов: {}".format(tier.min_army), "Рекомендуемый отряд: {}".format(rec_txt), "Грузоподъёмность: {}".format(carry)]
    if rec and not rec.get("carrier"):
        # Честное предупреждение: без обозников груз несут только бойцы, а это немного.
        text.append("⚠ Обозников нет: больше {} добычи отряд не унесёт.".format(carry))
    keyboard = Keyboard().row().add(Text("🚩 Отправить отряд {} {}".format(x, y))).add(Text("⚔ Всей армией {} {}".format(x, y)))
    keyboard.row().add(Text("🚩 Другим отрядом {} {}".format(x, y)))
    keyboard.row().add(Text("🏠 Главная")).add(Text("Назад"))
    await message.answer("\n".join(text), keyboard=keyboard.get_json())
    # Источник открытия карточки: список курганов или карта.
    vp = _menu_map_viewport(player)
    await db.set_menu(player["vk_id"], "kurgan:{}:{}:{}{}".format(x, y, back if back == "kurgans" else "map", ":map={}:{}".format(*vp) if vp else ""))


async def show_kurgan_compose(message, player, x, y, back="map"):
    """Выбор состава на курган: свой отряд вместо готового."""
    discoveries = await db.get_discoveries(player["vk_id"])
    d = next((row for row in discoveries
              if row["x"] == int(x) and row["y"] == int(y)), None)
    if not d:
        await message.answer("Курган не найден среди разведанных. Отправь патруль.")
        return
    tier = next((t for t in TIERS if t.tier == d["tier"]), TIERS[0])
    army = await db.get_army(player["vk_id"])
    free = {s: c for s, c in army.items() if int(c or 0) > 0}
    lines = ["⛏ {} ({},{}) — состав".format(tier.title, x, y),
             "Минимум воинов: {}".format(tier.min_army)]
    if free:
        lines.append(headed("⚔ Доступно войска:", army_lines(free)))
    else:
        lines.append("⚠ Доступного войска нет — всё в походах и гарнизонах.")
    lines.append("\nФормат: «отправить отряд {} {} пехота 10 обозники 2»".format(
        int(x), int(y)))
    kb = Keyboard()
    kb.row().add(Text("🚩 Отправить отряд {} {}".format(x, y)))
    kb.row().add(Text("⚔ Всей армией {} {}".format(x, y)))
    kb.row().add(Text("🏠 Главная")).add(Text("Назад"))
    await message.answer("\n".join(lines), keyboard=kb.get_json())
    vp = _menu_map_viewport(player)
    await db.set_menu(player["vk_id"], "kurgancompose:{}:{}:{}{}".format(
        x, y, back if back == "kurgans" else "map",
        ":map={}:{}".format(*vp) if vp else ""))


async def send_kurgans_menu(message, player):
    discoveries = await db.get_discoveries(player["vk_id"])
    lines = ["⛏ Курганы — разведано: {}".format(len(discoveries))]
    for i, d in enumerate(discoveries, 1):
        tier = next((t for t in TIERS if t.tier == d["tier"]), TIERS[0])
        lines.append("{}. {} ({}, {})".format(i, tier.title, d["x"], d["y"]))
    keyboard = Keyboard()
    # VK ограничивает клавиатуру 10 строками; список остаётся компактным,
    # а полный доступ к точке сохраняется через «курган X Y».
    for index, d in enumerate(discoveries[:7], 1):
        tier = next((t for t in TIERS if t.tier == d["tier"]), TIERS[0])
        keyboard.row().add(Text("{} ⛏ {} ({};{})".format(index, tier.title, d["x"], d["y"])))
    keyboard.row().add(Text("🔍 Исследовать")).add(Text("🏠 Главная")).add(Text("Назад"))
    await message.answer("\n".join(lines) if discoveries else "Пока курганы не найдены.", keyboard=keyboard.get_json())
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


def _archkurgan_return_message(state, now: float) -> str:
    """Ответ на штурм поверженной орды: срок берём из самого состояния.

    «Через 10–14 дней» — срок от падения, а не от сегодня: после недели
    ожидания он врал бы вдвое. Тот же расчёт, что в карточке (`respawn_at_of`),
    даёт точный остаток, а `fmt_wait` — привычную запись «3 д. 4 ч.».
    """
    from game.archkurgan import respawn_at_of
    from screens.common import fmt_wait

    left = int((respawn_at_of(state) or 0) - now)
    if left > 0:
        return "💀 Архикурган уже повержен. Орда вернётся через {}.".format(fmt_wait(left))
    return "💀 Архикурган уже повержен. Орда вернётся со дня на день."


def _archkurgan_army_lines(state) -> list:
    """Армия орды столбиком: сколько всего, насколько сильна и кто в ней.

    Сила — боевая, та же, что стоит в отчёте о бое («орда: …»), а не мощь
    без строя: игрок сравнивает её со своей ратью и должен видеть одно число,
    а не два об одном войске.

    Один и тот же вид в неделю покоя и в бою: игрок готовится по тому же
    составу, который потом встретит. Имена — орды, а не родов игрока: в
    карточке видно, из кого именно состоит толпа.
    """
    from game.archkurgan import horde_battle_power, horde_composition

    total = sum(n for n in (state.remaining_army or {}).values() if n > 0)
    if not total:
        return ["👹 Армия орды: неизвестна"]
    lines = ["👹 Армия орды: {}".format(warriors(total)),
             "   сила: {}".format(horde_battle_power(state))]
    lines += ["   • {}: {}".format(name, count)
              for name, count in horde_composition(state.remaining_army)]
    return lines


async def show_archkurgan_card(message, player):
    """Карточка Архикургана на карте."""
    from game.archkurgan import (
        ARCHKURGAN_X, ARCHKURGAN_Y, player_attack_remaining,
        respawn_at_of, state_from_raw,
    )
    from screens.common import RES_TITLES, _as_dict, fmt_duration, fmt_wait

    raw = await db.get_arch_kurgan_state()
    state = state_from_raw(raw)
    now = time.time()

    lines = ["💀 Архикурган — ({};{})".format(ARCHKURGAN_X, ARCHKURGAN_Y)]

    if not state.alive:
        if state.fallen_time:
            days_since = int((now - state.fallen_time) / 86400)
            lines.append("🔥 Уничтожен {} д. назад".format(days_since))
            left = int((respawn_at_of(state) or 0) - now)
            if left > 0:
                lines.append("⏳ Орда вернётся через {}".format(fmt_wait(left)))
            else:
                lines.append("⏳ Орда вернётся со дня на день")
        else:
            lines.append("💤 Ещё не пробудился")
    elif state.spawn_time and now < (state.grace_end or 0):
        left = int((state.grace_end or 0) - now)
        lines.append("🛡 Неделя покоя — осталось {}".format(fmt_wait(left)))
        lines.append("⚔ Орду можно бить после покоя")
        lines += _archkurgan_army_lines(state)
    else:
        lines.append("⚔ Активен! Эскалация: ×{:.1f}".format(state.escalation))
        lines += _archkurgan_army_lines(state)
        pool = state.pool or {}
        if pool:
            lines.append("💰 Сокровищница орды: {}".format(", ".join(
                "{} {}".format(RES_TITLES.get(r, r), v) for r, v in pool.items())))

    cd_left = player_attack_remaining(state, player["vk_id"], now)
    if state.alive and state.spawn_time and now >= (state.grace_end or 0) and cd_left > 0:
        lines.append("⏳ Твой следующий удар через {}".format(fmt_duration(int(cd_left))))

    # Таблица рекордов: топ-5 по урону орде за эту жизнь Архикургана.
    dmg = state.player_damage or {}
    if dmg:
        lines.append("")
        lines.append("🏆 Рекорды штурма (урон орде):")
        top = sorted(((int(k), v) for k, v in dmg.items() if v > 0), key=lambda x: -x[1])[:5]
        for i, (pid, d) in enumerate(top, 1):
            name = (_as_dict(await db.get_player(pid)) or {}).get("name") or "Воин"
            prefix = "🥇" if i == 1 else "🥈" if i == 2 else "🥉" if i == 3 else "{}.".format(i)
            lines.append("{} {} — {} урона".format(prefix, name, d))
        mine = dmg.get(str(player["vk_id"]), 0)
        if mine > 0:
            lines.append("Твой вклад: {} урона".format(mine))

    # Сила своей рати — тем же расчётом, каким бьётся штурм (`arch_attack_power`):
    # науки, реликвии, знамя и Двор волхвов идут в бой, и карточка без них
    # показывала рать слабее, чем она есть. Рать идёт та, что дома и свободна,
    # поэтому число совпадает со строкой «Наши силы» в отчёте.
    from game.archkurgan import arch_attack_power, rally_army
    from game.artefacts import artefact_bonuses
    from game.banners import banner_effects
    from game.buildings import volkhvy_buffs

    army = await db.get_army(player["vk_id"])
    free = {s: c for s, c in army.items() if int(c or 0) > 0}
    learned = await db.get_sciences(player["vk_id"])
    levels = await db.get_levels(player["vk_id"])
    arts = artefact_bonuses(await db.get_artefacts(player["vk_id"]))
    banners = banner_effects(await db.get_banners(player["vk_id"]))
    vol = volkhvy_buffs(levels.get("dvor_volkhvov", {}).get("level", 0))
    my_power = arch_attack_power(free, learned, artefact_attack=arts["attack"],
                                 banner_attack=banners["attack"], vol=vol)
    lines.append("")
    lines.append("⚔ Твоя сила: {}".format(my_power))

    # Рать в пути к орде: штурм идёт настоящим походом, и путь виден здесь.
    march_left = 0
    for m in await db.get_marches(player["vk_id"]):
        if m.get("kind") == "arch_attack":
            march_left = max(0, int(m.get("ready_at") or 0) - int(now))
            break
    if march_left > 0:
        lines.append("⚔ Рать идёт на штурм — придёт через {}".format(fmt_duration(march_left)))

    # Ратный сбор братчины против Архикургана: статус + кнопки.
    clan = await db.get_member_clan(player["vk_id"])
    arch_rally = await db.get_arch_rally(clan["id"]) if clan else None
    from game.clan_rights import may
    can_rally = bool(clan) and may(clan, "marches")
    # Остаток — целыми секундами: с дробным `now` `fmt_duration` печатал
    # хвост вида «19.30000000000001 с».
    rally_left = int(arch_rally["arrive_at"]) - int(now) if arch_rally else 0
    rally_joined = bool(arch_rally) and any(
        int(c["vk"]) == int(player["vk_id"]) for c in arch_rally["contributions"])
    if arch_rally and rally_left > 0:
        # Кто уже в дружине и кто ещё идёт к орде — в порядке прихода.
        marching = await db.get_rally_marches(clan["id"], "arch_rally")
        people = [(int(c["vk"]), c["army"], True) for c in arch_rally["contributions"]]
        people += [(int(m["vk_id"]), m["army"], False) for m in marching]
        # Срок прихода каждой рати в пути: по нему видно, кого ещё ждёт сбор.
        on_road_at = {int(m["vk_id"]): int(m["ready_at"]) for m in marching}
        total = sum(sum(army.values()) for _vk, army, _here in people)
        on_road = sum(sum(m["army"].values()) for m in marching)
        rally_joined = rally_joined or any(vk == int(player["vk_id"])
                                           for vk, _army, _here in people)
        tail = " ({} в пути)".format(on_road) if on_road else ""
        lines.append("")
        lines.append("💀 Сбор братчины: {}{}".format(warriors(total), tail))
        # Сколько осталось до выступления — сразу под счётом, а не в хвосте
        # перечня: десять строк участников отодвигали срок за край экрана.
        # Число берётся из свежей записи сбора, поэтому после продления
        # (когда вступил опоздавший) видно уже новое время.
        lines.append("   ⏳ выступление через {}".format(fmt_duration(rally_left)))
        # Сила дружины — тем же расчётом, каким бьёт сбор: общая рать, науки
        # всех участников, реликвии/знамя и Двор волхвов инициатора. Иначе
        # с ордой сравнивались только воины, а не сила.
        learned_rally = set()
        for vk, _army, _here in people:
            learned_rally |= await db.get_sciences(vk)
        init = int(arch_rally["initiator"])
        init_arts = artefact_bonuses(await db.get_artefacts(init))
        init_banners = banner_effects(await db.get_banners(init))
        init_levels = await db.get_levels(init)
        init_vol = volkhvy_buffs(init_levels.get("dvor_volkhvov", {}).get("level", 0))
        boosts = dict(artefact_attack=init_arts["attack"],
                      banner_attack=init_banners["attack"], vol=init_vol)
        rally_power = arch_attack_power(rally_army([a for _vk, a, _h in people]),
                                        learned_rally, **boosts)
        lines.append("   сила: {}".format(rally_power))
        # Вклад каждого — по той же общей прибавке, поэтому числа складываются
        # в силу дружины и видно, кого ещё звать. Десять строк на всех — предел,
        # о прочих только счёт, иначе карточка перестанет влезать в сообщение.
        shown = 10
        for vk, army, here in people[:shown]:
            who = (_as_dict(await db.get_player(vk)) or {}).get("name") or "Воин"
            lead = " (вожак)" if vk == init else ""
            # У рати в пути называется и свой срок: по нему видно, успевает ли
            # она к выступлению и кого сбор ждёт дольше всех.
            road = "" if here or vk not in on_road_at else ", придёт через {}".format(
                fmt_duration(max(0, on_road_at[vk] - int(now))))
            lines.append("   • {}{} — сила {}, {}{}".format(
                who, lead, arch_attack_power(army, learned_rally, **boosts),
                warriors(sum(army.values())),
                ("" if here else ", в пути") + road))
        if len(people) > shown:
            lines.append("   …и ещё {} в сборе".format(len(people) - shown))
        # Реликвия, знамя и Двор волхвов считаются с вожака одного, поэтому
        # без пометки перечень читался как личные прибавки каждого.
        lead_gifts = []
        if init_banners["attack"] > 1:
            lead_gifts.append("знамя")
        if init_arts["attack"] > 1:
            lead_gifts.append("реликвия")
        if init_vol.get("attack", 0) or init_vol.get("health", 0):
            lead_gifts.append("Двор волхвов")
        if lead_gifts:
            gifts = (lead_gifts[0] if len(lead_gifts) == 1
                     else ", ".join(lead_gifts[:-1]) + " и " + lead_gifts[-1])
            lead_name = (_as_dict(await db.get_player(init)) or {}).get("name") or "Воин"
            lines.append("   вожак сбора {} — его {} крепят всю дружину".format(
                lead_name, gifts))

    kb = Keyboard()
    # Две кнопки, как у города и лагеря: «Атаковать» отправляет всю свободную
    # рать, «Выбрать войско» открывает подбор состава.
    can_attack = (state.alive and state.spawn_time and now >= (state.grace_end or 0)
                  and cd_left <= 0 and march_left <= 0)
    if can_attack:
        kb.row().add(Text("⚔ Атаковать Архикурган")).add(Text("⚔ Выбрать войско"))
    kb.row().add(Text("🏠 Главная")).add(Text("Назад"))
    horde_ready = state.alive and state.spawn_time and now >= (state.grace_end or 0)
    if horde_ready and can_rally and not arch_rally:
        kb.row().add(Text("⚔ Сбор на Архикурган"))
    if arch_rally and rally_left > 0 and not rally_joined:
        kb.row().add(Text("⚔ Вступить в сбор"))

    await message.answer("\n".join(lines), keyboard=kb.get_json())
    # «Назад» вернёт на тот кадр карты, откуда открыли карточку.
    vp = _menu_map_viewport(player)
    await db.set_menu(player["vk_id"], "archkurgan{}".format(":map={}:{}".format(*vp) if vp else ""))


def _archkurgan_loss_lines(report: dict) -> list:
    """Потери штурма: сколько выбыло до лечения, кто не вернётся и кого выходили.

    Счёт тот же, что в карточке боя (`game.battle_report.losses_total`): иначе
    род, выхоженный целиком, виден только у лекарей, и кажется, будто птиц
    воскрешают из ничего.
    """
    from game.battle_report import losses_total

    lines = []
    if report.get("saved_a"):
        lines.append("⚔ Выбыло из строя: {}".format(
            losses_total(report.get("losses_a"), report["saved_a"])))
    if report.get("losses_a"):
        lines += _bullets("⚔ Потери:", report["losses_a"], "−")
    if report.get("saved_a"):
        lines += _bullets("💚 Лекари вернули в строй:", report["saved_a"], "+")
    return lines


def _bullets(head: str, data: dict, sign: str) -> list:
    """Заголовок и под ним по пункту на строку — как в карточке боя.

    Рода зовутся как в игре (`ru_name`: «пехота», «ловчие птицы»), а ресурсы —
    тем же словом, что в отчётах о боях (`battle.RES_NAMES`).
    """
    from game.battle import RES_NAMES
    from game.textfmt import headed
    from game.units import ru_name

    items = ["{} {}{}".format(RES_NAMES.get(c) or ru_name(c), sign, n)
             for c, n in data.items() if n]
    return headed((head.strip().rstrip(": ") or "Добыча") + ":", items).splitlines()


async def show_archkurgan_compose(message, player):
    """Выбор состава рати на штурм Архикургана.

    Тот же путь, что у похода на город или лагерь: либо состав текстом
    («штурм пехота 10 обозники 5»), либо кнопкой вся свободная рать. На карточке
    обе кнопки рядом — «Атаковать» отправляет всё, «Выбрать войско» открывает
    этот экран.
    """
    from game.archkurgan import state_from_raw
    from screens.common import army_lines
    from game.textfmt import headed

    raw = await db.get_arch_kurgan_state()
    state = state_from_raw(raw)
    now = time.time()
    if not state.alive:
        await message.answer(_archkurgan_return_message(state, now))
        return
    if not state.spawn_time or now < (state.grace_end or 0):
        await message.answer("🛡 Архикурган ещё в неделе покоя.")
        return
    army = await db.get_army(player["vk_id"])
    free = {s: c for s, c in army.items() if c > 0}
    if not free:
        await message.answer("Нет свободного войска для удара по Архикургану: всё уже в походе.")
        return
    lines = ["⚔ Штурм Архикургана — выбери состав",
             headed("⚔ Доступно войска:", army_lines(free)),
             "Формат: «штурм пехота 10 обозники 5»"]
    kb = Keyboard().row().add(Text("⚔ Вся армия: архикурган")).row().add(Text("🏠 Главная")).add(Text("Назад"))
    await message.answer("\n".join(lines), keyboard=kb.get_json())
    vp = _menu_map_viewport(player)
    await db.set_menu(player["vk_id"], "archcompose{}".format(
        ":map={}:{}".format(*vp) if vp else ""))


async def try_archkurgan_attack(message, player, requested=None, full=False):
    """Выступить на штурм Архикургана: рать идёт к орде настоящим походом.

    Бой идёт по приходе рати (см. `resolve_archkurgan_attack`): кнопка лишь
    выводит войско из города, и его видно в «Походах», как любую чужую рать.
    Состав — вся свободная рать (`full`) или выбранные роды (`requested`);
    без выбора открывается экран подбора, как у похода на город.
    """
    from game import march
    from game.archkurgan import (
        ARCHKURGAN_ATTACK_CD, ARCHKURGAN_X, ARCHKURGAN_Y,
        player_attack_remaining, state_from_raw,
    )
    from screens.common import fmt_duration

    raw = await db.get_arch_kurgan_state()
    state = state_from_raw(raw)
    now = time.time()
    if not state.alive:
        await message.answer(_archkurgan_return_message(state, now))
        return
    if not state.spawn_time or now < (state.grace_end or 0):
        await message.answer("🛡 Архикурган ещё в неделе покоя.")
        return

    vk_id = player["vk_id"]
    # Кулдаун между ударами: один игрок не может выносить орду серией штурмов.
    # Чистим протухшие записи заодно, чтобы не копить мусор в состоянии.
    state.player_attack_cd = {k: t for k, t in (state.player_attack_cd or {}).items()
                              if now - t < ARCHKURGAN_ATTACK_CD}
    cd_left = player_attack_remaining(state, vk_id, now)
    if cd_left > 0:
        await message.answer("⏳ Рать отдыхает после прошлого удара. Следующий штурм через {}.".format(
            fmt_duration(int(cd_left))))
        return
    army = await db.get_army(vk_id)
    # Походное войско уже списано из армии города — свободна вся рать дома.
    free = {s: c for s, c in army.items() if c > 0}
    if not free:
        await message.answer("Нет свободного войска для удара по Архикургану: всё уже в походе.")
        return
    if requested is None and not full:
        await show_archkurgan_compose(message, player)
        return
    # Выбранных родов может не оказаться (уже ушли в поход) — тогда ведём
    # боевой строй, как у похода на город, и не берём лишнего.
    sent = dict(free) if full else select_army(free, requested or split_army_local(free)[0], True)
    if not sent:
        await message.answer("Нужен хотя бы один боец.")
        return
    fx = player["map_x"] if player.get("map_x") is not None else 100
    fy = player["map_y"] if player.get("map_y") is not None else 100
    eta = await march.travel_eta(vk_id, fx, fy, ARCHKURGAN_X, ARCHKURGAN_Y, sent)
    # Заявка на рать: два нажатия подряд не выведут её дважды.
    if not await db.take_army(vk_id, sent):
        await message.answer("Войско уже ушло.")
        return
    try:
        await db.start_march(vk_id, ARCHKURGAN_X, ARCHKURGAN_Y, sent, eta,
                             kind="arch_attack", target_kind="archkurgan")
    except Exception:
        # Рать уже списана из города: без возврата она пропала бы насовсем.
        await db.add_army_multi(vk_id, sent)
        await message.answer("Не удалось отправить рать: войско осталось дома.")
        return
    # Кулдаун пишется по бою, а не по выступлению: пока рать в пути, орда цела.
    remain = {s: free.get(s, 0) - sent.get(s, 0) for s in free}
    home = ", ".join("{} ×{}".format(UNIT_BY_CODE[s].title, n)
                     for s, n in remain.items() if n > 0)
    await message.answer("⚔ Рать выступила к Архикургану — придёт через {}.{}{}".format(
        fmt_duration(max(0, eta - int(now))),
        "\n🚩 Состав: " + ", ".join(
            "{} ×{}".format(UNIT_BY_CODE[s].title, n) for s, n in sent.items()) if sent else "",
        "\n🏠 В городе осталось: {}.".format(home) if home else "\n🏠 В городе войска не осталось."))


async def resolve_archkurgan_attack(march):
    """Рать дошла до Архикургана: одиночный штурм орды.

    Зовёт задачник походов (`game.sweepers._process_march`) в срок прихода:
    рать дерётся на месте, а уцелевшие идут домой обратным маршем.
    """
    from dataclasses import asdict
    from game.archkurgan import (
        ARCHKURGAN_X, ARCHKURGAN_Y, mark_fallen, state_from_raw,
        apply_horde_losses, arch_attack_power, archkurgan_banner_winner,
        archkurgan_fall_loot, archkurgan_fall_rewards, archkurgan_loot,
        resolve_archkurgan_battle,
    )
    from game.artefacts import ARTEFACT_BY_CODE, artefact_bonuses
    from game.banners import banner_effects
    from game.buildings import volkhvy_buffs
    from game.messaging import notify
    from game.resolve import _schedule_returns
    from screens.common import RES_TITLES, _as_dict

    vk_id = int(march["vk_id"])
    free = {s: c for s, c in (march.get("army") or {}).items() if c > 0}
    if not free:
        return
    now = time.time()
    raw = await db.get_arch_kurgan_state()
    state = state_from_raw(raw)
    # Орды нет или она в покое — рать поворачивает домой, как и сбор братчины.
    if not state.alive or not state.spawn_time or now < (state.grace_end or 0):
        await _schedule_returns([(vk_id, free)], ARCHKURGAN_X, ARCHKURGAN_Y)
        await notify(vk_id, "🏳 Рать дошла до Архикургана, но орда не вышла на бой. Рать повернула домой.")
        return

    learned = await db.get_sciences(vk_id)
    levels = await db.get_levels(vk_id)
    arts = artefact_bonuses(await db.get_artefacts(vk_id))
    banners = banner_effects(await db.get_banners(vk_id))
    vol = volkhvy_buffs(levels.get("dvor_volkhvov", {}).get("level", 0))
    # Жрецы благословляют рать перед сечей: вклад растёт с их числом (с
    # убывающей отдачей), поэтому «дежурной десяткой» тут не отделаешься.
    # Тот же расчёт ведёт сбор братчины — см. game.archkurgan.arch_attack_power.
    my_power = arch_attack_power(free, learned, artefact_attack=arts["attack"],
                                 banner_attack=banners["attack"], vol=vol)

    report = resolve_archkurgan_battle(state, free, my_power)

    # Потери — с рати в походе; лекари вернули раненых. Уцелевшие пойдут
    # домой обратным маршем, а не окажутся в городе телепортом.
    survivors = {s: c - report["losses_a"].get(s, 0) for s, c in free.items()}

    # Потери орды списываются с остатка; урон игрока — реально истреблённые
    # воины орды. Записываем до проверки на падение, чтобы финальный удар
    # тоже вошёл в зачёт таблицы рекордов.
    prev_horde = sum((state.remaining_army or {}).values())
    state.remaining_army = apply_horde_losses(state.remaining_army or {}, report["losses_d"])
    dealt = max(0, prev_horde - sum(state.remaining_army.values()))
    state.player_damage = state.player_damage or {}
    state.player_damage[str(vk_id)] = state.player_damage.get(str(vk_id), 0) + dealt
    slain = report["won"] and sum(state.remaining_army.values()) <= 0
    rewards = []
    pool_loot = {}
    if slain:
        mark_fallen(state, now)
        # Награды топ-3 по урону орде: серебро (50/30/20) + артефакт каждому.
        rewards = archkurgan_fall_rewards(state)
        for pid, _dmg, silver, art in rewards:
            await db.apply_robbery_loot(pid, {"silver": silver}, kind="archkurgan",
                                        note="орда пала — награда")
            await db.add_artefact(pid, art, 1)
        # Сокровищница орды достаётся тому, кто нанёс последний удар.
        pool_loot = {r: int(v) for r, v in (state.pool or {}).items() if int(v) > 0}
        state.pool = {}

    if report["won"]:
        # Победа платит долю убитой орды (dealt из prev_horde), падение —
        # становище целиком. Числа живут в game.balance, а считают их
        # `archkurgan_loot`/`archkurgan_fall_loot` — та же выдача, что
        # и в ратном сборе (game/sweepers).
        loot = (archkurgan_fall_loot(state) if slain
                else archkurgan_loot(state, dealt, prev_horde))
    else:
        loot = {}
    # Весь захваченный добр едет домой в одном обозе; в вести добыча и
    # сокровищница названы отдельно. Складывать надо, а не перекрывать: у обоих
    # словарей одни и те же ключи-ресурсы, и прежний `update` на добивающем
    # ударе подменял добычу падения маленькой сокровищницей (напр. 1 500 золота
    # вместо 79 тыс.), а большую часть обоза терял молча.
    carried = dict(loot)
    for res, amount in pool_loot.items():
        carried[res] = carried.get(res, 0) + amount

    # Знамя Орды — не братчине, а воину: его берёт тот, кто нанёс орде
    # наибольший урон за всю её жизнь.
    banner_granted = None
    banner_winner = None
    if slain:
        banner_winner = archkurgan_banner_winner(state)
        if banner_winner and await db.grant_banner(banner_winner, "ordy"):
            banner_granted = "Знамя Орды"

    # Кулдаун фиксируем после любого удара: даже проигранный штурм режет орду.
    state.player_attack_cd[str(vk_id)] = now
    await db.set_arch_kurgan_state(asdict(state))

    lines = ["💀 Штурм Архикургана — ({};{})".format(ARCHKURGAN_X, ARCHKURGAN_Y)]
    if report["won"]:
        lines.append("🔥 Победа! Орда отступила, понеся тяжёлые потери.")
    else:
        lines.append("💔 Поражение: рать дрогнула и отступила с потерями.")
    # Строки — как в карточке боя: силы одной строкой, а потери, вышедшие
    # лекарями и добыча — столбиком по пункту (`game.textfmt.headed`), рода
    # зовутся как в игре. В строку через запятую это уезжало вправо и на
    # телефоне читалось кашей.
    lines.append("Наши силы: {} · орда: {}".format(
        ceil(report["power_a"]), ceil(report["power_d"])))
    lines += _archkurgan_loss_lines(report)
    if report["won"]:
        # У павшей орды «осталось» — это ноль, и строка перед «Архикурган ПАЛ»
        # читалась нелепо: «Орды осталось: 0 воинов».
        if not slain:
            lines.append("👹 Орды осталось: {}".format(
                warriors(sum(state.remaining_army.values()))))
        # Добыча едет домой на обозе, как из чужого города: на склад она
        # попадёт по возвращении рати, и десятина уйдёт там же (game/sweepers,
        # обратный марш). Здесь ни склада, ни десятины — они ещё впереди.
        if loot:
            lines += _bullets("📦 Обоз везёт добычу — сдаст по возвращении рати",
                              loot, "+")
        if pool_loot:
            # Сокровищница едет тем же обозом, поэтому в `carried` она
            # сложена, а в вести названа своей строкой: иначе цифры обоза
            # читались бы как двойной счёт одного и того же.
            lines += _bullets("💰 Сокровищница орды взята", pool_loot, "+")
    if slain:
        lines.append("🏴 Архикурган ПАЛ! Орда рассеяна по степям.")
    if banner_granted:
        who = (_as_dict(await db.get_player(banner_winner)) or {}) if banner_winner else {}
        lines.append("🏳 Знамя Орды досталось {}. Наибольший урон орде!".format(
            who.get("name") or "воину"))
    if slain and rewards:
        medals = ["🥇", "🥈", "🥉"]
        lines.append("")
        lines.append("🏆 Награды за урон орде (топ-{}):".format(len(rewards)))
        for i, (pid, d, silver, art) in enumerate(rewards):
            name = (_as_dict(await db.get_player(pid)) or {}).get("name") or "Воин"
            art_title = ARTEFACT_BY_CODE[art].title if art in ARTEFACT_BY_CODE else art
            lines.append("{} {} — {} урона: {} серебра и «{}»".format(
                medals[i], name, d, silver, art_title))
        my_reward = next((r for r in rewards if r[0] == vk_id), None)
        if my_reward:
            art_title = ARTEFACT_BY_CODE[my_reward[3]].title if my_reward[3] in ARTEFACT_BY_CODE else my_reward[3]
            lines.append("Твоя награда: +{} серебра и артефакт «{}»".format(my_reward[2], art_title))
        # Остальным победителям — уведомление в «Вести» и личку.
        for pid, d, silver, art in rewards:
            if pid != vk_id:
                art_title = ARTEFACT_BY_CODE[art].title if art in ARTEFACT_BY_CODE else art
                await notify(pid,
                             "🏆 Архикурган ПАЛ! Ты вошёл в топ-{} по урону орде ({}).\n"
                             "🎁 Награда: {} серебра и артефакт «{}».".format(
                                 len(rewards), "{} урона".format(d), silver, art_title),
                             kind="general")
    full = "\n".join(lines)
    # Летопись читают списком: рода зовутся как в игре и тем же минусом, что
    # в карточке боя, — «пехота −18, ловчие птицы −11».
    from game.units import ru_name as _ru_name
    result = "потери: " + ", ".join(
        "{} −{}".format(_ru_name(c), n)
        for c, n in report["losses_a"].items()) if report["losses_a"] else ""
    await db.add_history(vk_id, "archkurgan", "💀", "Штурм Архикургана",
                         result, full=full)
    # Уцелевшие идут домой, а весть о штурме ждёт игрока в «Вестях». Добыча
    # едет с ними же и сдаётся на склад по прибытии.
    await _schedule_returns([(vk_id, survivors)], ARCHKURGAN_X, ARCHKURGAN_Y,
                            loot_by_owner={vk_id: carried} if carried else None)
    await notify(vk_id, full, kind="battle")
