"""Диспетчер команд и навигация по меню.

Самый «горячий» модуль интерфейса: нормализация команды, онбординг,
маршрутизация по экранам. Никаких циклических зависимостей: импортирует
только db/game/screens.
"""

import asyncio
import re

from vkbottle import Keyboard, Text

import config
import db
from runtime import log
from game import worldmap
from game import tick
from game import quests
from game.loyalty import loyalty_news
from game.messaging import clear_notify_mute
from game.buildings import BUILDING_BY_CODE, BUILDING_BY_TITLE, CATEGORIES
from game.sciences import SCIENCES, SCIENCE_GROUPS
from game.units import UNIT_BY_CODE, UNITS
from screens.commands import (
    norm, MENU_ALIASES, TOP_LEVEL_COMMANDS, INFO_HEAD, info_section,
)
from screens.common import (
    _as_dict, city_of, fmt_cost, kb_dismiss, kb_info, kb_main, kb_main_for,
    kb_menu, kb_numbers, kb_settings,
)
from screens.profile import send_profile
from screens.map import (
    send_map, send_kurgans_menu, show_kurgan_card, _menu_map_viewport, _back_to_map,
    show_archkurgan_card, show_archkurgan_compose,
)
from screens.quests import send_quests_menu
from screens.news import (send_digest_details, send_history_entry,
                          send_notifications_menu)
from screens.achievements import send_achievements_menu
from screens.tops import (
    send_tops_menu, send_top_cities, send_top_warlords, send_top_clans,
    send_top_deeds,
)
from screens.market import send_market_menu
from screens.science import send_science_menu, send_science_group_menu
from screens.academy import send_academy, try_buy_decree
from screens.caravan import handle_caravan_raid
from screens.caravan_send import try_caravan
from screens.tasks import send_tasks_menu
from screens.scrolls import send_scrolls_menu, try_buy_scroll
from screens.construction import (
    send_construction_categories, send_build_category, send_building_detail,
    send_buildings_list, try_build, handle_speedup_building,
)
from screens.army import (
    send_army_menu, send_hire_menu, send_garrisons_menu, send_unit_card,
    try_hire, try_dismiss,
)
from screens.estates import (
    resolve_estates_page,
    handle_estate_card, show_estate_capture_planner, handle_estate_capture,
    handle_estate_extend, handle_estate_garrison, handle_estate_garrison_return,
    send_estates_menu,
)
from screens.market_cmds import (
    handle_market_sell, handle_market_buy, handle_market_cancel,
    try_sell_dump, try_transfer,
)
from screens.camp import show_camp_card, show_camp_compose, try_destroy_camp
from screens.attacks import (
    try_attack, show_city_card, show_attack_planner,
    show_attack_compose, show_reinforce_compose, try_reinforce, try_spy,
)
from screens.rally import handle_rally
from screens.clan import (
    handle_clan, _try_create_clan, begin_input, send_clan_menu,
)
from screens.research import try_research
from screens.expeditions import try_scout, try_patrol, try_expedition


async def _pick_free_city_spot():
    """Свободная точка под город: не на чужих городах, владениях, лагерях
    и не на особых клетках (Архикурган, углы карты)."""
    cities = await db.get_all_city_coords()
    blocked = await db.get_occupied_world_cells()
    return worldmap.random_free_coords(cities, blocked=blocked)


async def ensure_coords(player):
    if player.get("map_x") is not None:
        return player
    for _ in range(20):
        x, y = await _pick_free_city_spot()
        result = await db.claim_city_coords(player["vk_id"], x, y)
        if result == "ok":
            player["map_x"] = x
            player["map_y"] = y
            return player
        if result not in ("city", "estate", "camp", "keep"):
            break
    raise RuntimeError("не удалось занять свободную клетку для города")


async def show_main_menu(message, player):
    player = _as_dict(player)
    await db.set_menu(message.from_id, "main")
    await send_profile(message, player)


# Экран настроек: один и тот же текст в двух местах (открытие из меню и возврат
# «Назад» из подтверждения перезапуска) — держим его константой, чтобы строки
# про имя и город не разъезжались.
SETTINGS_TEXT = (
    "⚙ Настройки\n\n"
    "👤 Имя в игре: «{}» — сменить: «ник <имя>»\n"
    "🏰 Город: «{}» — переименовать: «переименовать <название>»\n"
    "📍 Перенести город: «перенести X Y» — 15 серебра"
)


def settings_text(player) -> str:
    """Настройки с текущими именем и городом игрока: видно, что меняешь."""
    player = _as_dict(player)
    return SETTINGS_TEXT.format(player.get("name") or "Игрок", city_of(player))


async def _back_to_target(message, player, x, y):
    """«Назад» к цели на карте: у города и крепости свои карточки.

    На клетке стоит либо город, либо крепость братчины, а экраны состава и
    планировщика у них общие — по состоянию меню не видно, что там. Пустая
    клетка (цель сняли, пока экран висел) возвращает на карту.
    """
    x, y = int(x), int(y)
    if await db.get_city_at(x, y):
        await show_city_card(message, player, x, y)
        return
    if await db.get_keep_at(x, y):
        from screens.keep_foreign import send_foreign_keep

        await send_foreign_keep(message, player, x, y)
        return
    await send_map(message, player)


async def handle_navigation_command(message, player, command):
    # Сырой текст нужен крепости: имя города и подписи кнопок нельзя
    # пропускать через norm — он опускает регистр («Преславль» → «преславль»).
    raw = command
    command = norm(command)
    low = command.lower()
    if (low == "крепость" or low.startswith("крепость ")
            or command.startswith(worldmap.KEEP_MARK)
            or low.startswith("📜 изучить")
            or low.startswith("🎁") or low.startswith("дар ")
            or low.startswith("✉")):
        # Крепость братчины: в меню братчины подпись кнопки меняется со ступенью
        # («На Заставу», «В Кремль»), на карте крепость стоит под своим именем
        # («🏯 Преславль (46;46)»), кнопки дел несут их имена («изучить Острог»,
        # «поставить Острог, 2 ур»). Поэтому ведём такие команды по меткам, а не
        # по списку алиасов.
        from screens.keep import handle_keep
        await handle_keep(message, player, raw)
        return True
    if command == "меню":
        await message.answer("📋 Меню", keyboard=kb_menu())
        await db.set_menu(player["vk_id"], "menu")
        return True
    if command == "главная":
        await show_main_menu(message, player)
        return True
    if command == "назад":
        menu = player.get("menu") or "main"
        if menu.startswith("dismiss:"):
            # Запрос количества при роспуске: назад на экран «Найм».
            await send_hire_menu(message, player)
            return True
        if menu.startswith("input:"):
            kind = menu.split(":", 1)[1]
            if kind == "clan_name":
                await send_clan_menu(message, player)
            elif kind == "keep_found" or kind.startswith("keep_coords"):
                # Крепость ставит братчина — назад в её меню.
                await send_clan_menu(message, player)
            elif kind in ("city_name", "nick"):
                await message.answer(settings_text(player), keyboard=kb_settings())
                await db.set_menu(player["vk_id"], "settings")
            elif kind == "journal_refund":
                # Ждём номер записи — назад в журнал, откуда спросили.
                from screens.journal import send_journal
                await send_journal(message, player)
            else:
                await show_main_menu(message, player)
            return True
        if menu == "main" or menu.startswith("map:"):
            await show_main_menu(message, player)
        elif menu.startswith("kurgancompose:"):
            # Выбор состава на курган: назад к карточке кургана.
            rest = menu[len("kurgancompose:"):].split(":map=", 1)[0].split(":")
            back = rest[2] if len(rest) > 2 and rest[2] == "kurgans" else "map"
            from screens.map import show_kurgan_card
            await show_kurgan_card(message, player, int(rest[0]), int(rest[1]), back=back)
        elif menu.startswith("kurgan:"):
            # Карточка кургана: вернуться туда, откуда она открыта.
            if ":kurgans" in menu:
                await send_kurgans_menu(message, player)
            elif ":map=" in menu:
                mpart = menu.split(":map=", 1)[1].split(":")
                await send_map(message, player, int(mpart[0]) + 5, int(mpart[1]) + 5)
            else:
                await send_map(message, player)
        elif menu.startswith("archcompose"):
            # Состав штурма: назад к карточке Архикургана.
            await show_archkurgan_card(message, player)
        elif menu.startswith("archkurgan"):
            # Карточка Архикургана: назад на карту (тот же кадр).
            await _back_to_map(message, player, menu, prefix="archkurgan")
        elif menu.startswith("camp:"):
            # Карточка лагеря: назад на карту (тот же кадр).
            await _back_to_map(message, player, menu, prefix="camp:")
        elif menu.startswith("sitecompose:"):
            # Выбор состава для места: назад к его карточке.
            rest = menu[len("sitecompose:"):].split(":map=", 1)[0]
            x, y = (int(v) for v in rest.split(":")[:2])
            from screens.site import show_site_card
            await show_site_card(message, player, x, y)
        elif menu.startswith("site:"):
            # Карточка события на карте: назад на тот же кадр.
            await _back_to_map(message, player, menu, prefix="site:")
        elif menu.startswith("camp_compose:"):
            # Состав похода на лагерь: назад к карточке лагеря.
            rest = menu[len("camp_compose:"):].split(":map=", 1)[0]
            x, y = (int(v) for v in rest.split(":"))
            await show_camp_card(message, player, x, y)
        elif menu.startswith("estatecap:"):
            # Планировщик захвата владения: назад к карточке владения.
            rest = menu[len("estatecap:"):].split(":map=", 1)[0]
            x, y = (int(v) for v in rest.split(":"))
            await handle_estate_card(message, player, x, y)
        elif menu.startswith("estate_garrison:"):
            # Состав гарнизона: назад к карточке владения.
            rest = menu[len("estate_garrison:"):].split(":map=", 1)[0]
            x, y = (int(v) for v in rest.split(":"))
            await handle_estate_card(message, player, x, y)
        elif menu.startswith("estate:"):
            # Карточка владения: назад на карту (тот же кадр).
            await _back_to_map(message, player, menu, prefix="estate:")
        elif menu.startswith("city:"):
            # Карточка города: назад на карту (тот же кадр), а не в себя же.
            await _back_to_map(message, player, menu, prefix="city:")
        elif menu.startswith("planchoose:"):
            # Выбор замысла для похода без витязей: назад к составу похода.
            _m = menu.split(":")
            await show_attack_compose(message, player, int(_m[1]), int(_m[2]), "attack")
        elif menu.startswith("attackcompose:"):
            # Состав похода: назад к выбору вида похода.
            _m = menu.split(":")
            await show_attack_planner(message, player, int(_m[1]), int(_m[2]))
        elif menu.startswith("attackplan:"):
            # Выбор вида похода: назад к карточке города или крепости.
            _m = menu.split(":")
            await _back_to_target(message, player, int(_m[1]), int(_m[2]))
        elif menu.startswith("reinforce:"):
            # Состав подмоги: назад к карточке города или крепости.
            _m = menu.split(":")
            await _back_to_target(message, player, int(_m[1]), int(_m[2]))
        elif menu.startswith("caravan:"):
            # Сбор каравана: назад к карточке, с которой его открыли.
            _m = menu.split(":")
            await _back_to_target(message, player, int(_m[1]), int(_m[2]))
        elif menu == "kurgans" or menu.startswith("kurgans:"):
            # Список курганов: возвращаемся на тот кадр карты, откуда открыли.
            if menu.startswith("kurgans:"):
                try:
                    _, bx, by = menu.split(":")
                    await send_map(message, player, int(bx) + 5, int(by) + 5)
                    return True
                except ValueError:
                    pass
            await send_map(message, player)
        elif menu.startswith("unit:"):
            await send_hire_menu(message, player)
        elif menu.startswith("building:"):
            # Вернуться в категорию строительства, из которой открыто здание.
            cat = menu.split(":cat=", 1)[1] if ":cat=" in menu else None
            if cat:
                await send_build_category(message, player, cat)
            else:
                await send_construction_categories(message, player)
        elif menu.startswith("constr_cat"):
            # Список зданий категории: назад к разделам строительства.
            await send_construction_categories(message, player)
        elif menu == "build":
            # Разделы строительства: назад на главный экран.
            await show_main_menu(message, player)
        elif menu.startswith("history:"):
            # Полный отчёт записи: назад к «Вестям».
            await send_notifications_menu(message, player)
        elif menu.startswith("digest:"):
            # Раскрытая весть дня: назад к «Вестям».
            await send_notifications_menu(message, player)
        elif menu == "academy":
            # Учёный двор: назад к разделам исследований.
            await send_science_menu(message, player)
        elif menu == "research":
            # Разделы исследований: назад на главный экран.
            await show_main_menu(message, player)
        elif menu.startswith("research:"):
            # Раздел исследований: назад к списку разделов.
            await send_science_menu(message, player)
        elif menu in ("hire", "garrisons"):
            # Подменю раздела «Армия»: назад к его главному экрану.
            await send_army_menu(message, player)
        elif menu in ("army", "market", "estates", "tasks"):
            await show_main_menu(message, player)
        elif menu == "heroes":
            # «Дружина» открыта из раздела «Армия»: назад в Армию.
            await send_army_menu(message, player)
        elif menu == "bonuses":
            # «Бонусы» открыты из «Меню»: назад в меню.
            await message.answer("📋 Меню", keyboard=kb_menu())
            await db.set_menu(player["vk_id"], "menu")
        elif menu == "tops":
            # Сам подраздел «Списки»: назад в «📋 Меню».
            await message.answer("📋 Меню", keyboard=kb_menu())
            await db.set_menu(player["vk_id"], "menu")
        elif menu.startswith("tops:"):
            # Любой список: назад в подраздел «Списки».
            await send_tops_menu(message, player)
        elif menu.startswith("hero:ransom:confirm:"):
            # Подтверждение выкупа: назад к деталям витязя.
            from screens.heroes import send_hero_detail
            await send_hero_detail(message, player, menu.split(":", 3)[3])
        elif menu.startswith("hero:ransom:"):
            # Карточка павшего витязя (выкуп): назад к деталям витязя.
            from screens.heroes import send_hero_detail
            await send_hero_detail(message, player, menu.split(":", 2)[2])
        elif menu == "settings":
            # Настройки: назад на главный экран.
            await show_main_menu(message, player)
        elif menu == "notifications":
            # «Вести» открыты из «📋 Меню»: назад ведём туда, а не в сами себя.
            await message.answer("📋 Меню", keyboard=kb_menu())
            await db.set_menu(player["vk_id"], "menu")
        elif menu == "menu":
            await show_main_menu(message, player)
        elif menu.startswith("keep:foreign"):
            # Чужая крепость открыта с карты — туда же и назад, на тот же кадр.
            # `_back_to_map` уже импортирован выше — локальный импорт здесь
            # делал его локальной переменной и ронял соседние ветки («Назад»
            # с карточек владения и города падал с UnboundLocalError).
            await _back_to_map(message, player, menu, "keep:foreign")
        elif menu.startswith("keep"):
            # Крепость: из её разделов (Скрижаль, стройка) — в саму крепость,
            # а из крепости — в братчину, откуда её открывают.
            from screens.keep import send_keep
            clan = await db.get_member_clan(player["vk_id"])
            keep = await db.get_keep(clan["id"]) if clan else None
            if menu == "keep" or not (clan and keep):
                await send_clan_menu(message, player)
            else:
                await send_keep(message, player, clan, keep)
        elif menu.startswith("clan"):
            if menu == "clan:main":
                # Главное меню братчины: назад на главный экран, откуда её и
                # открывают кнопкой с 21.09 (раньше жила в «📋 Меню»).
                await show_main_menu(message, player)
            else:
                # Подменю братчины (казна, участники, дипломатия, сбор):
                # назад в главное меню братчины.
                await send_clan_menu(message, player)
        elif menu.startswith("restart:"):
            # Подтверждение перезапуска: назад в «Настройки».
            await message.answer(settings_text(player), keyboard=kb_settings())
            await db.set_menu(player["vk_id"], "settings")
        else:
            await message.answer("📋 Меню", keyboard=kb_menu())
            await db.set_menu(player["vk_id"], "menu")
        return True
    if command == "карта":
        player = await ensure_coords(_as_dict(player))
        menu = player.get("menu", "")
        if menu.startswith("map:"):
            parts = menu.split(":")
            if len(parts) == 3:
                await send_map(message, player, int(parts[1]) + 5, int(parts[2]) + 5)
            else:
                await send_map(message, player)
        else:
            await send_map(message, player)
        return True
    if command in ("исследовать", "🔍 исследовать"):
        player = await ensure_coords(_as_dict(player))
        await try_patrol(message, player, player["map_x"], player["map_y"])
        return True
    if command == "домой":
        player = await ensure_coords(_as_dict(player))
        await send_map(message, player, player["map_x"], player["map_y"])
        return True
    if command in ("карта влево", "карта вправо", "карта вверх", "карта вниз"):
        command = command.split()[1]
    if command in ("влево", "вправо", "вверх", "вниз"):
        menu = player.get("menu", "")
        parts = menu.split(":") if menu.startswith("map:") else []
        if len(parts) != 3:
            await message.answer("Карта не открыта.")
            return True
        _, xs, ys = parts
        x, y = int(xs), int(ys)
        dx = -10 if command == "влево" else 10 if command == "вправо" else 0
        dy = -10 if command == "вверх" else 10 if command == "вниз" else 0
        await send_map(message, player, x + dx + 5, y + dy + 5)
        return True
    if command == "рынок":
        await send_market_menu(message, player)
        return True
    if command in ("свитки", "📜 свитки"):
        fresh = player
        await send_scrolls_menu(message, fresh)
        return True
    if command in ("курганы", "⛏ курганы"):
        await send_kurgans_menu(message, player)
        return True
    if command in ("архикурган", "💀 архикурган"):
        await show_archkurgan_card(message, player)
        return True
    if command == "достижения":
        await send_achievements_menu(message, player)
        return True
    if command in ("знамёна", "🏳 знамёна"):
        from screens.banners import send_banners_screen
        await send_banners_screen(message, player)
        return True
    if command == "братчина":
        await handle_clan(message, player, command)
        return True
    if command == "исследования":
        await send_science_menu(message, player)
        return True
    if command in ("учёный двор", "ученый двор", "🏛 учёный двор"):
        await send_academy(message, player)
        return True
    if command == "указ" or command.startswith("указ "):
        from game.decrees import DECREES, resolve_decree
        d = resolve_decree(command[len("указ"):].strip())
        if d:
            await try_buy_decree(message, player, d)
        else:
            await message.answer("Указы: {}.".format(
                ", ".join(x.title for x in DECREES)))
        return True
    if command in ("текущие дела", "⏳ текущие дела", "город"):
        if command == "город":
            await show_main_menu(message, player)
        else:
            await send_tasks_menu(message, player)
        return True
    if command == "вести":
        await send_notifications_menu(message, player)
        return True
    # Журнал движений ресурсов: своё добро видит каждый, чужое и возврат — владелец.
    if command == "журнал" or command.startswith("журнал "):
        from screens.journal import (handle_journal, handle_journal_page,
                                     resolve_journal_page)
        # Листание: как и у владений, страница живёт в подписи кнопки.
        page = resolve_journal_page(command)
        if page is not None:
            await handle_journal_page(message, player, page)
        else:
            await handle_journal(message, player, raw)
        return True
    if command in ("поручения", "📜 поручения"):
        await send_quests_menu(message, player)
        return True
    if command == "строительство":
        await send_construction_categories(message, player)
        return True
    if command in ("здания",):
        await send_buildings_list(message, player)
        return True
    if command == "армия":
        await send_army_menu(message, player)
        return True
    if command == "найм":
        await send_hire_menu(message, player)
        return True
    if command == "гарнизоны":
        await send_garrisons_menu(message, player)
        return True
    if command in ("владения", "экспансия"):
        await send_estates_menu(message, player)
        return True
    if command == "списки":
        await send_tops_menu(message, player)
        return True
    if command == "списки города":
        await send_top_cities(message, player)
        return True
    if command == "списки воеводы":
        await send_top_warlords(message, player)
        return True
    if command == "списки братчины":
        await send_top_clans(message, player)
        return True
    if command == "списки подвиги":
        await send_top_deeds(message, player)
        return True
    if command == "инфо" or command.startswith("инфо "):
        # Справка — шапка и десять разделов: всё в одном сообщении не читалось.
        key = command.split(" ", 1)[1].strip() if " " in command else ""
        await message.answer(info_section(key) or INFO_HEAD, keyboard=kb_info())
        await db.set_menu(player["vk_id"], "main")
        return True
    if command == "настройки":
        await message.answer(settings_text(player), keyboard=kb_settings())
        await db.set_menu(player["vk_id"], "settings")
        return True
    if command == "техническое":
        from runtime import VERSION, STARTED_AT
        from screens.common import fmt_duration
        uptime = fmt_duration(max(0, int(__import__("time").time() - STARTED_AT)))
        await message.answer(
            "🛠 Техническое\n\n"
            "Твой ID: {}\n"
            "Версия: {}\n"
            "Аптайм бота: {}\n\n"
            "Глава братчины приглашает тебя по этому ID:\n"
            "«братчина пригласить <ID>».".format(player["vk_id"], VERSION, uptime),
            keyboard=kb_settings())
        return True
    if command == "начать заново подтвердить":
        await do_restart(message, player, confirm=True)
        return True
    if command == "начать заново":
        await do_restart(message, player)
        return True
    return False


async def menu_select(message, player, n):
    menu = player.get("menu") or "main"
    n = int(n)
    if menu == "build":
        cats = list(CATEGORIES)
        if 1 <= n <= len(cats):
            await send_build_category(message, player, cats[n - 1])
        else:
            await message.answer("Выбери раздел цифрой от 1 до {}.".format(len(cats)))
        return
    if menu.startswith("constr_cat:"):
        cat = menu.split(":", 2)[1]
        codes = CATEGORIES.get(cat, {}).get("codes", [])
        if 1 <= n <= len(codes):
            await send_building_detail(message, player, codes[n - 1], cat=cat)
        else:
            await message.answer("Выбери здание цифрой от 1 до {}.".format(len(codes)))
        return
    if menu in ("army", "hire"):
        # Цифра на экране найма открывает карточку рода. Состояние "army"
        # оставлено для игроков со старым меню в базе после обновления.
        if 1 <= n <= len(UNITS):
            await send_unit_card(message, player, UNITS[n - 1].code)
        else:
            await message.answer("Выбери номер войска от 1 до {}.".format(len(UNITS)))
        return
    if menu == "heroes":
        # Цифра на экране «Дружина»: игрок привык выбирать род цифрой —
        # открываем карточку соответствующего витязя.
        from screens.common import HERO_BTN_NAMES
        from game.heroes import resolve_hero_code
        from screens.heroes import send_hero_detail
        if 1 <= n <= len(HERO_BTN_NAMES):
            code = resolve_hero_code(HERO_BTN_NAMES[n - 1])
            if code:
                await send_hero_detail(message, player, code)
                return
        await message.answer("Выбери номер витязя от 1 до {}.".format(len(HERO_BTN_NAMES)))
        return
    if menu.startswith("unit:"):
        code = menu.split(":", 1)[1]
        unit = UNIT_BY_CODE.get(code)
        if unit and n in (1, 5, 10):
            await try_hire(message, player, unit, n)
        else:
            await message.answer("Выбери количество: 1, 5 или 10.")
        return
    if menu == "academy":
        from game.decrees import DECREES
        if 1 <= n <= len(DECREES):
            await try_buy_decree(message, player, DECREES[n - 1])
        else:
            await message.answer("Выбери указ цифрой от 1 до {}.".format(len(DECREES)))
        return
    if menu == "research":
        await message.answer("Выбери раздел.")
        return
    if menu.startswith("research:"):
        group = menu.split(":", 1)[1]
        done = await db.get_sciences(player["vk_id"])
        available = [s for s in SCIENCES if s.code not in done and s.group == group]
        if 1 <= n <= len(available):
            await try_research(message, player, available[n - 1].code)
        else:
            await message.answer("Выбери науку цифрой от 1 до {}.".format(len(available)))
        return
    if menu == "kurgans" or menu.startswith("kurgans:"):
        ds = await db.get_discoveries(player["vk_id"])
        if 1 <= n <= len(ds):
            await show_kurgan_card(message, player, ds[n - 1]["x"], ds[n - 1]["y"], back="kurgans")
        else:
            await message.answer("Выбери номер кургана из списка.")
        return
    if menu == "scrolls":
        from game.scrolls import SCROLLS
        if 1 <= n <= len(SCROLLS):
            await try_buy_scroll(message, player, SCROLLS[n - 1])
        else:
            await message.answer("Выбери свиток цифрой от 1 до {}.".format(len(SCROLLS)))
        return


async def _welcome_start(message, player):
    vk = player["vk_id"]
    fresh = await db.get_player(vk)
    await message.answer(
        ("🏰 Ты основал городище в ({};{}).\n\n"
         "Стройка начинается с Двора дровосека.\n"
         "Вокруг — дикие племена и курганы.")
        .format(fresh["map_x"], fresh["map_y"]),
        keyboard=await kb_main_for(player))
    await db.set_menu(vk, "main")


async def do_restart(message, player, confirm=False):
    vk = player["vk_id"]
    if not confirm:
        kb = Keyboard(inline=True)
        kb.row().add(Text("✅ Да, начать заново"))
        kb.row().add(Text("🏠 Главная")).add(Text("Назад"))
        await message.answer(
            "💥 Начать игру заново?\n\n"
            "Город, войско, ресурсы, науки, владения и весь прогресс будут "
            "безвозвратно стёрты. Ты начнёшь с нуля, выбрав новое место.",
            keyboard=kb.get_json())
        await db.set_menu(vk, "restart:confirm")
        return
    await db.reset_player(vk)
    for _ in range(20):
        x, y = await _pick_free_city_spot()
        if await db.create_player(vk, "Игрок", "polyane", x=x, y=y):
            await _welcome_start(message, player)
            return
    await message.answer("Свободная клетка не найдена.")


_PLAYER_LOCKS: dict = {}


def _player_lock(vk_id: int):
    """Замок: одно сообщение игрока за раз.

    Зачем. Каждое сообщение ВК приходит своей задачей (`asyncio.create_task`
    в vkbottle), а обработчик работает по снимку состояния: ленивый тик
    (`game.tick.collect`) читает казну в начале сообщения и сдаёт её в конце
    абсолютными числами. Два сообщения одного игрока, сошедшиеся на одном
    городе, значили «прочитал — решил — записал» дважды: тик второго возвращал
    на склад только что списанное первым, и стройка или найм оставались без
    оплаты (гналось `scripts/test_double_action_race.py`: «списано не ровно
    один раз», 0 вместо 100). Замок делает два нажатия подряд
    последовательными — ровно так они и приходят в чате.

    Чего он не касается: фоновых задачников (набеги, обучение, марши,
    стройки). Они пишут своими заявками, и там, где запись идёт абсолютными
    числами по снимку, общая с замком серая зона остаётся.
    """
    lock = _PLAYER_LOCKS.get(vk_id)
    if lock is None:
        lock = _PLAYER_LOCKS[vk_id] = asyncio.Lock()
    return lock


async def route_message(message):
    """Обработать сообщение под замком игрока (см. `_player_lock`)."""
    vk_id = int(message.from_id)
    async with _player_lock(vk_id):
        return await _route_message(message)


async def _cmd_digest_expand(message, player, command, raw, head, parts, vk_id):
    """Раскрытие вести дня: «Курганы» и «Набеги» с экрана дел.

    Стоит первым в списке, раньше всех значков: «⛏» — это ещё и карточка
    кургана, и кнопка «⛏ добыть», а слово «курганы» — ещё и раздел курганов.
    Без этой ветки нажатие уходило в «Не понял, о каком кургане речь» или
    в чужой раздел; старые подписи «⛏ Разобрать курганы» и «📜 Разобрать
    набеги» в уже отправленных вестях тоже работают.
    """
    from game import digest as _digest

    # «Курганы» и «Набеги» — кнопки отчётов на экране дел. Слово одно, поэтому
    # решает экран: из дел и из самих отчётов — разбор дня, а с карты и из
    # меню «Курганы» остаётся разделом курганов.
    from_reports = str(player.get("menu") or "").startswith(("tasks", "digest"))
    if command in ("📜 разобрать набеги", "набеги"):
        kind = _digest.RAID
    elif command == "⛏ разобрать курганы" or (from_reports and command == "курганы"):
        kind = _digest.KURGAN
    else:
        return False
    await send_digest_details(message, player, kind)
    return True


async def _cmd_dismiss_all(message, player, command, raw, head, parts, vk_id):
    """Ответ «все» на вопрос «Сколько распустить?»."""
    # «все» — ответ на вопрос «Сколько распустить?» (кнопка в kb_dismiss).
    if command == "все":
        menu = str(player.get("menu") or "")
        if menu.startswith("dismiss:"):
            u = UNIT_BY_CODE.get(menu.split(":", 1)[1])
            if u:
                await try_dismiss(message, player, u.code, 10 ** 9)
                return True
        await message.answer("Распустить войско можно командой «распустить <род> <число>» — "
                             "например, «распустить пехота 20»; весь род разом — «распустить все пехота».")
        return True
    return False


async def _cmd_top_level(message, player, command, raw, head, parts, vk_id):
    """Разделы верхнего уровня и справка («инфо», «журнал», «курганы»)."""
    low = command.lower()
    if (command in TOP_LEVEL_COMMANDS or command in MENU_ALIASES
            or command.startswith("инфо ")  # «инфо карта» — раздел справки
            or command.startswith("журнал")  # «журнал вернуть 12», «журнал Игрок»
            or command.startswith("⛏ ") or command.startswith(worldmap.KEEP_MARK)
            or command.startswith(("🏘 ", "🌫 ", "🕯 ", "💎 ",
                                   "⚔ разорить деревню ",
                                   "⚔ обезвредить засаду ",
                                   "📜 взять знание ", "💰 взять золото ",
                                   "⛏ добыть "))
            or low.startswith("📜 изучить")
            or low.startswith("🎁") or low.startswith("дар ")
            or low.startswith("✉")
            or low.startswith("крепость ")
            or command == "указ" or command.startswith("указ ")
            or command in ("исследовать", "курганы")):
        if player and await handle_navigation_command(message, player, raw):
            return True
    return False


async def _cmd_estates_page(message, player, command, raw, head, parts, vk_id):
    """Листание списка владений по номеру страницы."""
    # Листание списка владений: кнопка несёт номер страницы в своей подписи.
    _page = resolve_estates_page(command)
    if _page is not None:
        await send_estates_menu(message, player, _page)
        return True
    return False


async def _cmd_heroes(message, player, command, raw, head, parts, vk_id):
    """Витязи: список, детали, выкуп павших."""
    # Витязи: список, детали, выкуп павших (кнопка в разделе «Армия»).
    if command in ("витязи", "⚔ витязи", "дружина", "⚔ дружина"):
        from screens.heroes import send_heroes_screen
        await send_heroes_screen(message, player)
        return True
    if command == "витязь выкупить":
        await message.answer("Кого выкупить? «витязь выкупить Зареслав Вещий» — имя из «Дружины».")
        return True
    if command.startswith("витязь выкупить "):
        from screens.heroes import handle_hero_ransom
        await handle_hero_ransom(message, player, command[len("витязь выкупить "):].strip())
        return True
    if command == "💫 выкупить (12 💠)":
        # Кнопка в карточке павшего витязя — шаг подтверждения.
        from screens.heroes import send_hero_ransom_confirm
        await send_hero_ransom_confirm(message, player)
        return True
    if command == "✅ да, выкупить":
        # Подтверждение выкупа: списываем серебро и оживляем витязя.
        from screens.heroes import do_hero_ransom_confirm
        await do_hero_ransom_confirm(message, player)
        return True
    if command.startswith("витязь "):
        from screens.heroes import send_hero_detail
        await send_hero_detail(message, player, command[len("витязь "):].strip())
        return True
    return False


async def _cmd_bonuses_artefacts(message, player, command, raw, head, parts, vk_id):
    """Бонусы и артефакты."""
    if command.startswith("⚔ "):
        # Инлайн-кнопка витязя на экране «Дружина»: «⚔ Хотен» и т.п.
        from game.heroes import resolve_hero_code
        code = resolve_hero_code(command[2:].strip())
        if code:
            from screens.heroes import send_hero_detail
            await send_hero_detail(message, player, code)
            return True
    if command in ("⚡ бонусы", "бонусы"):
        # Кнопка «Меню»: все активные усиления игрока одним списком.
        from screens.bonuses import send_bonuses_menu
        await send_bonuses_menu(message, player)
        return True
    if command in ("🧿 артефакты", "артефакты"):
        # Инлайн-кнопка на главном экране: список артефактов и их эффекты.
        from screens.artefacts import send_artefacts_menu
        await send_artefacts_menu(message, player)
        return True
    return False


async def _cmd_marches_intercept(message, player, command, raw, head, parts, vk_id):
    """Походы, караваны и перехват."""
    # «Походы»: дозор Гильдии разведчиков — чужие караваны и рати в пути.
    if command in ("походы", "🗺 походы", "караваны", "🐎 караваны"):
        from screens.hunts import send_hunts_screen
        await send_hunts_screen(message, player)
        return True
    if command.startswith("перехват "):
        parts = command[len("перехват "):].split()
        if len(parts) >= 2 and parts[0].isdigit() and parts[1].isdigit():
            rest = parts[2:]
            full = "всей" in rest or "армией" in rest
            if full:
                rest = [w for w in rest if w not in ("всей", "армией")]
            count = int(rest[0]) if rest and rest[0].isdigit() else None
            if count is not None and count <= 0:
                await message.answer("Число воинов должно быть больше нуля.")
                return True
            # Караван догоняет конница («перехват X Y [N]»), чужую рать бьют
            # всей армией или выбранным отрядом («перехват X Y пехота 10 …»).
            requested = {}
            if rest and not full:
                from game.units import resolve_unit
                for i in range(0, len(rest) - 1, 2):
                    u = resolve_unit(rest[i])
                    if u and rest[i + 1].isdigit():
                        requested[u.code] = int(rest[i + 1])
            from screens.hunts import try_intercept
            await try_intercept(message, player, parts[0], parts[1], count=count,
                                selected=requested, full=full)
        else:
            await message.answer(
                "Формат: «перехват X Y» — вся конница на караван;\n"
                "«перехват X Y N» — N всадников;\n"
                "«перехват X Y всей армией» — вся армия на чужую рать;\n"
                "«перехват X Y пехота 10 обозники 2» — выбранный отряд.")
        return True
    return False


async def _cmd_research_page(message, player, command, raw, head, parts, vk_id):
    """Раздел исследований по группе."""
    # Раздел исследований: «исследования <название группы>».
    if command.startswith("исследования "):
        key = command.split(" ", 1)[1]
        group = next((g for g, t in SCIENCE_GROUPS
                      if g == key
                      or key == t.split(" ", 1)[-1].lower()
                      or key in t.split(" ", 1)[-1].lower().split()), None)
        if group:
            if player:
                await send_science_group_menu(message, player, group)
            return True
    return False


async def _cmd_caravan(message, player, command, raw, head, parts, vk_id):
    """Караван: разграбить и отправить."""
    # Разграбление купеческого каравана конницей.
    if command == "караван разграбить":
        if player:
            await handle_caravan_raid(message, player)
        return True
    # Караван другому игроку: «караван X Y дерево 500 обозники 6 пехота 20».
    # Груз несут обозники, при них идёт охрана; кнопка карточки несёт одни
    # координаты — тогда открывается экран сбора.
    if command.startswith("караван ") or command == "караван" \
            or command.startswith("📦 караван"):
        # Метка кнопки идёт перед словом («📦 караван 34 34»), команда —
        # после («караван 34 34 дерево 500»): координаты стоят сразу за ним.
        words = command.split()
        rest = words[words.index("караван") + 1:]
        if len(rest) >= 2 and rest[0].isdigit() and rest[1].isdigit():
            await try_caravan(message, player, int(rest[0]), int(rest[1]), rest[2:])
        else:
            await message.answer("Формат: «караван X Y дерево 500 обозники 6».")
        return True
    return False


async def _cmd_clear_notifications(message, player, command, raw, head, parts, vk_id):
    """Очистка вестей."""
    # Очистка известий («Вести»).
    if command == "очистить вести":
        if player:
            # Чистим и известия, и летопись — «Вести» показывают оба раздела,
            # иначе записи об экспедициях/походах оставались после «очистить».
            await db.clear_notifications(vk_id)
            await db.clear_history(vk_id)
            kb = Keyboard().row().add(Text("🏠 Главная")).add(Text("Назад")).get_json()
            await message.answer("🧹 Известия и летопись очищены.", keyboard=kb)
            await db.set_menu(vk_id, "notifications")
        return True
    return False


async def _cmd_input_journal(message, player, command, raw, head, parts, vk_id):
    """Ввод: возврат займа из журнала."""
    # Номер записи журнала: владелец называет его ответом на вопрос бота.
    if player.get("menu") == "input:journal_refund":
        from screens.journal import handle_refund_input
        await handle_refund_input(message, player, raw)
        return True
    return False


async def _cmd_input_clan_create(message, player, command, raw, head, parts, vk_id):
    """Ввод: название новой братчины."""
    # Имя братчины вводится отдельным сообщением после кнопки «Создать братчину».
    if player.get("menu") in ("clan:create", "input:clan_name"):
        await _try_create_clan(message, player, raw)
        return True
    return False


async def _cmd_input_keep_found(message, player, command, raw, head, parts, vk_id):
    """Ввод: крепость, найденная в разведке."""
    # Крепость братчины: имя и клетка вводятся ответом на вопрос бота.
    if player.get("menu") == "input:keep_found":
        from screens.keep import handle_found_input
        await handle_found_input(message, player, raw)
        return True
    return False


async def _cmd_input_campaign_target(message, player, command, raw, head, parts, vk_id):
    """Ввод: цель похода братчины."""
    # Общий поход из крепости: цель похода вводится ответом на вопрос бота.
    if player.get("menu") == "input:campaign_target":
        from screens.rally import handle_campaign_input
        await handle_campaign_input(message, player, raw)
        return True
    return False


async def _cmd_input_keep_coords(message, player, command, raw, head, parts, vk_id):
    """Ввод: координаты крепости братчины."""
    if str(player.get("menu") or "").startswith("input:keep_coords:"):
        from screens.keep import handle_coords_input
        name = str(player["menu"]).split(":", 2)[2]
        await handle_coords_input(message, player, name, raw)
        return True
    return False


async def _cmd_input_city_name(message, player, command, raw, head, parts, vk_id):
    """Ввод: название городища."""
    if player.get("menu") == "input:city_name":
        if not raw:
            await message.answer("Напиши название городища. Или «дальше»: оставлю «Новое городище».")
            return True
        if command == "дальше":
            name = "Новое городище"
        else:
            name = raw[:40]
        await db.set_city_name(vk_id, name)
        await db.set_menu(vk_id, "main")
        # Заодно подсказываем про имя игрока: у всех новичков оно безликое
        # («Игрок»), а меняется только вручную.
        await message.answer(
            "✏ Городище названо «{}».\n"
            "👤 Своё имя в игре можно задать так: «ник <имя>» или в «⚙ Настройках»."
            .format(name), keyboard=await kb_main_for(player))
        await send_profile(message, _as_dict(await db.get_player(vk_id)))
        return True
    return False


async def _cmd_input_nick(message, player, command, raw, head, parts, vk_id):
    """Ввод: имя игрока."""
    # Новый ник: игрок вводит имя после кнопки «👤 Сменить имя» или «ник».
    if player.get("menu") == "input:nick":
        from screens.profile import try_set_nick
        tokens = raw.split()
        # Вместо имени игрок мог написать саму команду («ник Волк») — берём
        # второе слово, иначе «ник» уехал бы в ник.
        if tokens and norm(tokens[0]) == "ник":
            raw = " ".join(tokens[1:])
        await try_set_nick(message, player, raw)
        return True
    return False


async def _cmd_input_dismiss(message, player, command, raw, head, parts, vk_id):
    """Ввод: сколько войска распустить."""
    # Роспуск войска: игрок вводит количество после «распустить <род>».
    if player.get("menu") and str(player["menu"]).startswith("dismiss:"):
        code = str(player["menu"]).split(":", 1)[1]
        u = UNIT_BY_CODE.get(code)
        if not u:
            await db.set_menu(vk_id, "army")
            return True
        if command.isdigit() and int(command) > 0:
            await try_dismiss(message, player, u.code, int(command))
        else:
            await message.answer("Сколько «{}» распустить? Введи число или «все».".format(u.title), keyboard=kb_dismiss())
        return True
    return False


async def _cmd_build_digit(message, player, command, raw, head, parts, vk_id):
    """Стройка текстом, снос и цифра из меню."""
    if command.startswith("🏗 улучшить "):
        label = " ".join(command.split()[2:])
        building = BUILDING_BY_CODE.get(label) or BUILDING_BY_TITLE.get(label)
        if not building:
            await message.answer("Здание не найдено.")
        else:
            await try_build(message, player, building)
        return True
    if command.startswith("🧱 снести "):
        await message.answer("🧱 Снос зданий убрали: постройка окончательна.")
        return True
    if command.isdigit():
        await menu_select(message, player, int(command))
        return True
    return False


async def _cmd_kurgans(message, player, command, raw, head, parts, vk_id):
    """Вход в курганы из кнопки экрана."""
    if player.get("menu", "").startswith("kurgans") and command.startswith("⛏ "):
        try:
            button_parts = command.split()
            coords = button_parts[-1].strip("()") if ";" in button_parts[-1] else "{};{}".format(button_parts[-2], button_parts[-1])
            bx, by = (int(v.strip("(;")) for v in coords.split(";"))
            await show_kurgan_card(message, player, bx, by, back="kurgans")
        except (ValueError, IndexError):
            await message.answer("Не понял, о каком кургане речь.")
        return True
    return False


# Места на карте: слово команды и вид места.
_SITE_HEADS = {"деревня": "village", "засада": "ambush",
              "капище": "shrine", "залежь": "deposit"}


async def _cmd_site(message, player, head, parts):
    """Место на карте: «залежь 57 57» — карточка, «… обозники 3» — свой отряд."""
    from screens.site import (action_for, show_site_card, show_site_compose,
                              try_site_action)

    if not (parts[1].isdigit() and parts[2].isdigit()):
        await message.answer(
            "Формат: «{} X Y» или «{} X Y пехота 10 обозники 3».".format(head, head))
        return
    x, y = int(parts[1]), int(parts[2])
    rest = parts[3:]
    if not rest:
        await show_site_card(message, player, x, y)
        return
    action = action_for(_SITE_HEADS[head])
    if any(w in ("вся", "всей", "рать", "ратью", "армия", "армией") for w in rest):
        await try_site_action(message, player, x, y, action, full=True)
        return
    from game.units import resolve_unit

    requested = {}
    for i in range(0, len(rest) - 1, 2):
        unit = resolve_unit(rest[i])
        if unit and rest[i + 1].isdigit():
            requested[unit.code] = int(rest[i + 1])
    if not requested:
        await show_site_compose(message, player, x, y)
        return
    await try_site_action(message, player, x, y, action, selected=requested)


def _map_jump(tokens) -> tuple | None:
    """Клетки прыжка из того, как игрок их набрал: «5 5», «5;5», «(5;5)», «5:5»."""
    text = " ".join(tokens).strip().strip("()")
    for sep in (";", ",", ":", "/"):
        text = text.replace(sep, " ")
    nums = [w for w in text.split() if w.lstrip("-").isdigit()]
    if len(nums) < 2:
        return None
    return int(nums[-2]), int(nums[-1])


async def _cmd_map(message, player, command, raw, head, parts, vk_id):
    """Команды карты: разведка, атака, штурм, владения, походы."""
    if head in _SITE_HEADS and len(parts) >= 3:
        await _cmd_site(message, player, head, parts)
        return True
    if head == "карта":
        # Прыжок по карте: «карта 5 5», а также «5;5», «(5;5)», «5:5» — в игре
        # координаты показываются как «(100;100)», и игрок несёт их в команду
        # вместе со скобками и точкой с запятой.
        xy = _map_jump(parts[1:])
        if xy:
            await send_map(message, player, *xy)
            return True
        if len(parts) > 1:
            await message.answer("Куда прыгнуть? «карта 5 5» — клетки X и Y.")
            return True
    if head in ("разведка", "атака", "курган") and len(parts) >= 3:
        try:
            x, y = int(parts[-2]), int(parts[-1])
        except ValueError:
            await message.answer("Формат: команда X Y")
            return True
        if parts[0] == "разведка":
            await try_scout(message, player, x, y)
        elif parts[0] == "атака":
            await show_attack_planner(message, player, x, y)
        else:
            # Карточка кургана по команде «курган X Y»: «Назад» — на карту.
            await show_kurgan_card(message, player, x, y, back="map")
        return True
    if command.startswith("⏳ текущие дела"):
        await send_tasks_menu(message, player)
        return True
    if not command.startswith("⛏ добыть ") and (
            command.startswith("⛏ ")
            or (player.get("menu", "").startswith("kurgans") and "⛏" in command)):
        try:
            coord = parts[-1].strip("()") if ";" in parts[-1] else "{};{}".format(parts[-2], parts[-1])
            x, y = (int(v.strip("(;")) for v in coord.split(";"))
            await show_kurgan_card(message, player, x, y, back="kurgans" if player.get("menu", "").startswith("kurgans") else "map")
        except (ValueError, IndexError):
            await message.answer("Не понял, о каком кургане речь.")
        return True
    elif raw.startswith("🏞 "):
        try:
            await handle_estate_card(message, player, int(parts[-2]), int(parts[-1]))
        except (ValueError, IndexError):
            await message.answer("Не понял, о каком владении речь.")
        return True
    if parts and parts[0] == "👁":
        try:
            await try_scout(message, player, int(parts[-2]), int(parts[-1]))
        except (ValueError, IndexError):
            await message.answer("Формат: «разведка X Y».")
        return True
    if command.startswith("🛡 подмога отрядом "):
        try:
            # Половина строя и до пяти обозников — тот же расчёт, что в карточке.
            await try_reinforce(message, player, int(parts[-2]), int(parts[-1]),
                                quick=True)
        except (ValueError, IndexError):
            await message.answer("Формат: «подмога отрядом X Y».")
        return True
    if parts and parts[0] == "🛡" and not command.startswith(("🛡 отправить гарнизон",
                                                             "🛡 гарнизон всей армией",
                                                             "🛡 гарнизон отрядом",
                                                             "🛡 другим отрядом",
                                                             "🛡 подмога отрядом")):
        full = "всей армией" in command
        try:
            await try_reinforce(message, player, int(parts[-2]), int(parts[-1]), full=full)
        except (ValueError, IndexError):
            await message.answer("Формат: «подмога X Y».")
        return True
    if command in ("⚔ атаковать архикурган", "атаковать архикурган"):
        from screens.map import try_archkurgan_attack
        await try_archkurgan_attack(message, player, full=True)
        return True
    # Состав штурма Архикургана: экран подбора, вся рать или роды текстом —
    # тем же путём, что у похода на город и на лагерь.
    if command in ("⚔ выбрать войско", "выбрать войско", "⚔ выбрать отряд", "выбрать отряд"):
        await show_archkurgan_compose(message, player)
        return True
    if command.startswith(("⚔ вся армия: архикурган", "вся армия: архикурган",
                           "⚔ атаковать архикурган всей армией", "атаковать архикурган всей армией")):
        from screens.map import try_archkurgan_attack
        await try_archkurgan_attack(message, player, full=True)
        return True
    if head in ("штурм", "⚔ штурм") or (parts and parts[0] == "штурм"):
        rest = parts[1:]
        requested = {}
        for i in range(0, len(rest) - 1, 2):
            unit = __import__("game.units", fromlist=["resolve_unit"]).resolve_unit(rest[i])
            if unit and rest[i + 1].isdigit():
                requested[unit.code] = int(rest[i + 1])
        from screens.map import try_archkurgan_attack
        if not requested:
            await message.answer("Формат: «штурм пехота 10 обозники 5».")
            return True
        await try_archkurgan_attack(message, player, requested=requested)
        return True
    if command.startswith(("⚔ атака ", "⚔ атаковать город ", "⚔ атаковать ")) and not command.startswith("⚔ атаковать владение "):
        if len(parts) < 3 or not parts[-2].isdigit() or not parts[-1].isdigit():
            await message.answer("Формат: «атака X Y».")
            return True
        await show_attack_planner(message, player, int(parts[-2]), int(parts[-1]))
        return True
    if command.startswith("🏰 "):
        try:
            coord = parts[-1].strip("()") if ";" in parts[-1] else "{};{}".format(parts[-2], parts[-1])
            x, y = (int(v.strip("(;")) for v in coord.split(";"))
            await show_city_card(message, player, x, y)
        except (ValueError, IndexError):
            await message.answer("Не понял, о каком городе речь.")
        return True
    if command.startswith("🔥 лагерь "):
        try:
            await show_camp_card(message, player, int(parts[-2]), int(parts[-1]))
        except (ValueError, IndexError):
            await message.answer("Формат: «лагерь X Y».")
        return True
    if command.startswith(("🏘 ", "🌫 ", "🕯 ", "💎 ")):
        try:
            from screens.site import show_site_card
            await show_site_card(message, player, int(parts[-2]), int(parts[-1]))
        except (ValueError, IndexError):
            await message.answer("Не понял, о каком месте речь.")
        return True
    if command.startswith(("⚔ отправить отряд без охраны ",
                           "⚔ отправить отряд с охраной ")):
        from screens.site import action_for, try_site_action
        escort = command.startswith("⚔ отправить отряд с охраной ")
        try:
            x, y = int(parts[-2]), int(parts[-1])
            site = await db.get_site_at(x, y)
            if not site:
                await message.answer("Здесь уже пусто.")
            else:
                await try_site_action(message, player, x, y,
                                      action_for(site["kind"]), escort=escort)
        except (ValueError, IndexError):
            await message.answer("Не понял, о каком месте речь.")
        return True
    if command.startswith("⚔ другим отрядом "):
        from screens.site import show_site_compose
        try:
            await show_site_compose(message, player, int(parts[-2]), int(parts[-1]))
        except (ValueError, IndexError):
            await message.answer("Не понял, о каком месте речь.")
        return True
    if command.startswith("⚔ вся рать "):
        from screens.site import action_for, try_site_action
        try:
            x, y = int(parts[-2]), int(parts[-1])
            site = await db.get_site_at(x, y)
            if not site:
                await message.answer("Здесь уже пусто.")
            else:
                await try_site_action(message, player, x, y,
                                      action_for(site["kind"]), full=True)
        except (ValueError, IndexError):
            await message.answer("Не понял, о каком месте речь.")
        return True
    if command.startswith(("⚔ разорить деревню ", "⚔ обезвредить засаду ",
                           "📜 взять знание ", "💰 взять золото ", "⛏ добыть ")):
        from screens.site import try_site_action
        if command.startswith("⚔ разорить деревню "):
            action = "raid"
        elif command.startswith("⚔ обезвредить засаду "):
            action = "clear"
        elif command.startswith("📜 взять знание "):
            action = "science"
        elif command.startswith("💰 взять золото "):
            action = "gold"
        else:
            action = "mine"
        try:
            await try_site_action(message, player, int(parts[-2]), int(parts[-1]), action)
        except (ValueError, IndexError):
            await message.answer("Формат: команда X Y")
        return True
    if command.startswith("⚔ выбрать войско "):
        try:
            await show_camp_compose(message, player, int(parts[-2]), int(parts[-1]))
        except (ValueError, IndexError):
            await message.answer("Формат: «выбрать войско X Y».")
        return True
    if command.startswith("лагерь поход "):
        try:
            x, y = int(parts[2]), int(parts[3])
            requested = {}
            for i in range(4, len(parts) - 1, 2):
                unit = __import__("game.units", fromlist=["resolve_unit"]).resolve_unit(parts[i])
                if unit and parts[i + 1].isdigit():
                    requested[unit.code] = int(parts[i + 1])
            await try_destroy_camp(message, player, x, y, selected=requested)
        except (ValueError, IndexError):
            await message.answer("Формат: «лагерь поход X Y пехота 10 обозники 5».")
        return True
    if command.startswith("⚔ вся армия: лагерь "):
        try:
            await try_destroy_camp(message, player, int(parts[-2]), int(parts[-1]), full=True)
        except (ValueError, IndexError):
            await message.answer("Не понял, о каком походе речь.")
        return True
    if command.startswith("разорить лагерь ") or command.startswith("⚔ разорить лагерь "):
        try:
            # Отряд под ватагу, а не вся рать: состав считает `camp._sortie`,
            # и тот же состав показан в карточке лагеря до нажатия.
            await try_destroy_camp(message, player, int(parts[-2]), int(parts[-1]),
                                   auto=True)
        except (ValueError, IndexError):
            await message.answer("Формат: «разорить лагерь X Y».")
        return True
    for prefix, kind in (("💰 грабёж без витязей ", "rob"),
                         ("грабёж без витязей ", "rob"),
                         ("⛓ рабы без витязей ", "slaves"),
                         ("рабы без витязей ", "slaves")):
        if command.startswith(prefix):
            try:
                await try_attack(message, player, int(parts[-2]), int(parts[-1]),
                                 march_kind=kind, full=True, no_heroes=True)
            except (ValueError, IndexError):
                await message.answer("Не понял, куда идёт рать.")
            return True
    for prefix, kind in (("💰 грабёж всей армией ", "rob"), ("⛓ рабы всей армией ", "slaves")):
        if command.startswith(prefix):
            try:
                await try_attack(message, player, int(parts[-2]), int(parts[-1]), march_kind=kind, full=True)
            except (ValueError, IndexError):
                await message.answer("Не понял, куда идёт рать.")
            return True
    # Поход — одной грамматикой на всех путях: «⚔ поход 12 34», «поход 12 34
    # натиском пехота 10», «⚔ поход без витязей 12 34» и кнопки замыслов.
    # Раньше текстовый состав и «без витязей» шли мимо выбора замысла —
    # теперь он разбирается из тех же слов.
    _words = command.split()
    if _words and _words[0] == "⚔":
        _words = _words[1:]
    if _words and _words[0] == "поход":
        _words = _words[1:]
    _attack_words = bool(_words) and (
        command.startswith(("⚔ поход ", "поход "))
        or _words[0] in ("натиском", "осадой", "флангом", "ударом", "удар"))
    if _attack_words:
        from screens.attacks import parse_attack_command, show_plan_choose
        parsed = parse_attack_command(_words)
        if parsed["x"] is None:
            await message.answer("Формат: «поход X Y пехота 10 обозники 2».")
            return True
        x, y = parsed["x"], parsed["y"]
        if parsed["no_heroes"] and not (parsed["army"] or parsed["full"] or parsed["plan"]):
            # «Без витязей» без всего прочего — сначала замысел, потом выход.
            await show_plan_choose(message, player, x, y)
        elif parsed["army"] or parsed["full"] or parsed["plan"]:
            await try_attack(message, player, x, y,
                             requested=parsed["army"] or None,
                             march_kind="attack",
                             full=parsed["full"] or not parsed["army"],
                             no_heroes=parsed["no_heroes"],
                             plan=parsed["plan"] or None)
        else:
            await show_attack_compose(message, player, x, y, "attack")
        return True
    for prefix, kind in (("💰 грабёж ", "rob"), ("⛓ рабы ", "slaves")):
        if command.startswith(prefix):
            try:
                await show_attack_compose(message, player, int(parts[-2]), int(parts[-1]), kind)
            except (ValueError, IndexError):
                await message.answer("Не понял, куда идёт рать.")
            return True
    if command.startswith("⚔ захватить владение ") or command.startswith("⚔ атаковать владение "):
        try:
            await handle_estate_capture(message, player, int(parts[-2]), int(parts[-1]))
        except (ValueError, IndexError):
            await message.answer("Формат: «захватить владение X Y».")
        return True
    if command.startswith("⚔ захватить всей армией "):
        try:
            await handle_estate_capture(message, player, int(parts[-2]), int(parts[-1]), full=True)
        except (ValueError, IndexError):
            await message.answer("Формат: «владение захват X Y всей армией».")
        return True
    if command.startswith("⚔ захватить отрядом "):
        # Кнопка карточки: стандартный отряд на владение без гарнизона.
        try:
            await handle_estate_capture(message, player, int(parts[-2]), int(parts[-1]), quick=True)
        except (ValueError, IndexError):
            await message.answer("Не понял, на какое владение идёт отряд.")
        return True
    if command.startswith("🛡 подмога "):
        try:
            await try_reinforce(message, player, int(parts[-2]), int(parts[-1]))
        except (ValueError, IndexError):
            await message.answer("Формат: «подмога X Y».")
        return True
    return False


async def _cmd_expedition(message, player, command, raw, head, parts, vk_id):
    """Экспедиция на курган: отправить отряд."""
    # Экспедиция на курган: кнопка («🚩 отправить отряд X Y») и текстовая команда
    # («отправить отряд X Y»). Хвост «всей армией» отправляет всю свободную рать.
    if command.startswith("🚩 другим отрядом "):
        try:
            from screens.map import show_kurgan_compose
            await show_kurgan_compose(message, player, int(parts[-2]), int(parts[-1]))
        except (ValueError, IndexError):
            await message.answer("Формат: «другим отрядом X Y».")
        return True
    if command.startswith(("🚩 отправить отряд ", "отправить отряд ")):
        tokens = command.split()
        coords = [t for t in tokens if t.isdigit()]
        if len(coords) < 2:
            await message.answer("Формат: «отправить отряд X Y».")
            return True
        x, y = int(coords[0]), int(coords[1])
        d = next((row for row in await db.get_discoveries(player["vk_id"])
                  if int(row["x"]) == x and int(row["y"]) == y), None)
        if not d:
            from game.archkurgan import ARCHKURGAN_X, ARCHKURGAN_Y
            if (x, y) == (int(ARCHKURGAN_X), int(ARCHKURGAN_Y)):
                await message.answer("Это Архикурган.")
                return True
            if await db.get_estate_at(x, y):
                await message.answer("Это владение.")
                return True
            await message.answer("Этот курган не найден среди разведанных.")
            return True
        full = "всей" in tokens or "армией" in tokens
        await try_expedition(message, player, int(d["tier"]), x, y,
                             discovery_id=d["id"],
                             selected=await db.get_army(player["vk_id"]) if full else None)
        return True
    if command.startswith("⚔ всей армией "):
        try:
            parts = command.split()
            d = next((row for row in await db.get_discoveries(player["vk_id"]) if int(row["x"]) == int(parts[-2]) and int(row["y"]) == int(parts[-1])), None)
            if not d:
                await message.answer("Этот курган не найден среди разведанных.")
                return True
            await try_expedition(message, player, int(d["tier"]), int(parts[-2]), int(parts[-1]), discovery_id=d["id"], selected=await db.get_army(player["vk_id"]))
        except (ValueError, IndexError):
            await message.answer("Не понял, куда идёт отряд.")
        return True
    return False


async def _cmd_estate_speedup(message, player, command, raw, head, parts, vk_id):
    """Продлить владение, достроить здание."""
    # Стоки серебра: продлить обычное владение, достроить здание. Найм не
    # ускоряем — очередь найма идёт своим ходом.
    if command.startswith("⏳ продлить владение ") or command.startswith("продлить владение "):
        try:
            await handle_estate_extend(message, player, int(parts[-2]), int(parts[-1]))
        except (ValueError, IndexError):
            await message.answer("Формат: «продлить владение X Y».")
        return True
    if command.startswith("⚡ достроить ") or command.startswith("достроить "):
        target = BUILDING_BY_TITLE.get(" ".join(parts[1:]))
        if not target:
            await message.answer("Нет такого здания. Формат: «достроить <название>».")
            return True
        await handle_speedup_building(message, player, target)
        return True
    return False


async def _cmd_garrisons(message, player, command, raw, head, parts, vk_id):
    """Гарнизоны и их отзыв."""
    if command.startswith("🛡 отправить гарнизон "):
        try:
            await handle_estate_garrison(message, player, int(parts[-2]), int(parts[-1]))
        except (ValueError, IndexError):
            await message.answer("Формат: «отправить гарнизон X Y».")
        return True
    if command.startswith("🛡 гарнизон отрядом "):
        try:
            # Половина строя и до пяти обозников — тот же расчёт, что в карточке.
            await handle_estate_garrison(message, player, int(parts[-2]), int(parts[-1]),
                                        quick=True)
        except (ValueError, IndexError):
            await message.answer("Формат: «гарнизон отрядом X Y».")
        return True
    if command.startswith("🛡 другим отрядом "):
        try:
            await handle_estate_garrison(message, player, int(parts[-2]), int(parts[-1]))
        except (ValueError, IndexError):
            await message.answer("Формат: «другим отрядом X Y».")
        return True
    if parts and parts[0] == "гарнизон" and len(parts) >= 3:
        try:
            x, y = int(parts[1]), int(parts[2])
            requested = {}
            for i in range(3, len(parts) - 1, 2):
                unit = __import__("game.units", fromlist=["resolve_unit"]).resolve_unit(parts[i])
                if unit and parts[i + 1].isdigit():
                    requested[unit.code] = int(parts[i + 1])
            await handle_estate_garrison(message, player, x, y, selected=requested)
        except (ValueError, IndexError):
            await message.answer("Формат: «гарнизон X Y пехота 10 обозники 2».")
        return True
    if command.startswith("🛡 гарнизон всей армией ") or command.startswith("гарнизон всей армией "):
        try:
            await handle_estate_garrison(message, player, int(parts[-2]), int(parts[-1]), full=True)
        except (ValueError, IndexError):
            await message.answer("Формат: «гарнизон всей армией X Y».")
        return True
    # Отзыв гарнизона: и кнопкой (с домиком), и текстом без него — так, как
    # написано в справке.
    if command in ("🏠 вернуть гарнизон", "вернуть гарнизон",
                   "🏠 вернуть все гарнизоны", "вернуть все гарнизоны"):
        await handle_estate_garrison_return(message, player)
        return True
    if command.startswith("🏠 вернуть половину ") or command.startswith("вернуть половину "):
        try:
            await handle_estate_garrison_return(message, player,
                                               int(parts[-2]), int(parts[-1]), half=True)
        except (ValueError, IndexError):
            await message.answer("Формат: «вернуть половину X Y».")
        return True
    if command.startswith("🏠 вернуть гарнизон ") or command.startswith("вернуть гарнизон "):
        try:
            await handle_estate_garrison_return(message, player, int(parts[-2]), int(parts[-1]))
        except (ValueError, IndexError):
            await message.answer("Формат: «вернуть гарнизон X Y».")
        return True
    # Та же отзывка, но по-дружески: на карточке союзного города кнопка
    # подписана «моя подмога», потому что там рать и стоит подмогой.
    if command.startswith("🏠 вернуть мою подмогу ") or command.startswith("вернуть мою подмогу "):
        try:
            await handle_estate_garrison_return(message, player, int(parts[-2]), int(parts[-1]))
        except (ValueError, IndexError):
            await message.answer("Формат: «вернуть мою подмогу X Y».")
        return True
    return False


async def _cmd_scrolls(message, player, command, raw, head, parts, vk_id):
    """Свитки: купить."""
    if command.startswith("📜 свиток ") or command.startswith("свиток "):
        from game.scrolls import SCROLLS
        try:
            await try_buy_scroll(message, player, SCROLLS[int(parts[-1]) - 1])
        except (ValueError, IndexError):
            await message.answer("Выбери свиток цифрой.")
        return True
    return False


async def _cmd_build_hire(message, player, command, raw, head, parts, vk_id):
    """Стройка и найм текстом, роспуск войска."""
    if head in ("строить", "улучшить") and len(parts) >= 2:
        code = BUILDING_BY_TITLE.get(" ".join(parts[1:]))
        if code is None:
            code = BUILDING_BY_CODE.get(parts[1])
        if code:
            await try_build(message, player, code)
        else:
            await message.answer("Не знаю такого здания.")
        return True
    if head in ("нанять", "найм") and len(parts) >= 2:
        from game.units import resolve_unit
        count = int(parts[-1]) if parts[-1].isdigit() else 1
        query = " ".join(parts[1:-1]) if parts[-1].isdigit() else " ".join(parts[1:])
        u = resolve_unit(query) if query else None
        if not u:
            # «Нанять 50» после выбора юнита в «Армии» — нанимаем выбранный род.
            menu = player.get("menu") or ""
            if menu.startswith("unit:"):
                u = UNIT_BY_CODE.get(menu.split(":", 1)[1])
        if u:
            await try_hire(message, player, u, count)
        else:
            await message.answer("Кого нанять? Назови род войск.")
        return True
    # Роспуск — только командой: «распустить пехота 10» / «распустить все пехота».
    # Кнопок роспуска на экране «Найм» больше нет.
    if command.startswith("💸 распустить") or (parts and parts[0] == "распустить"):
        from game.units import resolve_unit
        tokens = command.split()
        query = tokens[2:] if tokens and tokens[0] == "💸" else tokens[1:]
        count = None
        if query and query[-1].isdigit():
            count = int(query.pop())
        if query and query[0] == "все":
            count = 10 ** 9
            query = query[1:]
        u = resolve_unit(" ".join(query)) if query else None
        if not u:
            await message.answer("Кого распустить? Укажи род войск, например «распустить пехота 10».")
            return True
        if count is not None:
            await try_dismiss(message, player, u.code, count)
        else:
            await db.set_menu(player["vk_id"], "dismiss:{}".format(u.code))
            await message.answer("Сколько «{}» распустить? Введи число или «все». За распущенных вернётся 20% затрат.".format(u.title), keyboard=kb_dismiss())
        return True
    return False


async def _cmd_research_full(message, player, command, raw, head, parts, vk_id):
    """Исследование и разбор боя из вестей."""
    if head == "исследование" and len(parts) >= 2:
        await try_research(message, player, parts[1])
        return True
    # «📜 Разбор боя N» — открывает сохранённую летопись конкретного боя.
    # Старое «📜 Полный отчёт N» принимается тоже: кнопки в уже отправленных
    # вестях никуда не делись, и игрок по ним ещё будет жать.
    if command.startswith("📜 разбор боя") or command.startswith("📜 полный отчёт"):
        tokens = command.split()
        entry_id = int(tokens[-1]) if len(tokens) >= 3 and tokens[-1].isdigit() else None
        if entry_id:
            await send_history_entry(message, player, entry_id)
        else:
            await send_notifications_menu(message, player)
        return True
    # «📜 Разобрать набеги» / «⛏ Разобрать курганы» раскрываются раньше, в самом
    # начале route_message: здесь они уже разобраны и сюда не доходят.
    return False


async def _cmd_patrol_spy(message, player, command, raw, head, parts, vk_id):
    """Патруль и шпионаж."""
    if head == "патруль":
        if len(parts) < 3 or not parts[1].isdigit() or not parts[2].isdigit():
            await message.answer("Формат: «патруль X Y».")
            return True
        x, y = int(parts[1]), int(parts[2])
        await try_patrol(message, player, x, y)
        return True
    elif command == "шпионаж":
        await message.answer("Формат: «шпионаж X Y».")
        return True
    if head == "шпионаж" and len(parts) >= 3:
        # Координаты обязаны быть числами: «шпионаж 1e999 5» раньше роняло
        # обработчик прямо в int().
        if not parts[1].isdigit() or not parts[2].isdigit():
            await message.answer("Формат: «шпионаж X Y».")
            return True
        await try_spy(message, player, int(parts[1]), int(parts[2]))
        return True
    return False


async def _cmd_reinforce_meet(message, player, command, raw, head, parts, vk_id):
    """Подмога и встречный бой."""
    if head == "подмога":
        if len(parts) >= 2 and parts[1] == "отзыв":
            await handle_estate_garrison_return(message, player)
        elif len(parts) >= 3 and parts[1].isdigit() and parts[2].isdigit():
            x, y = int(parts[1]), int(parts[2])
            rest = parts[3:]
            if not rest:
                await show_reinforce_compose(message, player, x, y)
            elif "всей" in rest or "армией" in rest:
                await try_reinforce(message, player, x, y, full=True)
            else:
                requested = {}
                for i in range(0, len(rest) - 1, 2):
                    unit = __import__("game.units", fromlist=["resolve_unit"]).resolve_unit(rest[i])
                    if unit and rest[i + 1].isdigit():
                        requested[unit.code] = int(rest[i + 1])
                await try_reinforce(message, player, x, y, selected=requested)
        else:
            # Кривая команда не должна уходить в пустоту: игрок ждёт ответа.
            await message.answer("Формат: «подмога X Y».")
        return True
    # Встречный бой: «встреча» — всей свободной ратью навстречу врагу,
    # «встреча X Y» — к конкретной точке, «встреча N» (и кнопка с экрана
    # «Походы» — «⚔ Встретить N») — по номеру рати из дозора,
    # «встреча пехота 50 …» — выбранным отрядом.
    if (parts and parts[0] in ("встреча", "встретить")) \
            or command.startswith("⚔ встретить"):
        from game.meet import try_meet
        from game.units import resolve_unit
        # Кнопка несёт эмодзи-префикс: «⚔ встретить 12» → кнопка, остальное — команда.
        _by_button = not (parts and parts[0] in ("встреча", "встретить"))
        rest = command.split()[2:] if _by_button else parts[1:]
        # «⚔ Встретить отрядом N» — половиной рати, остальное держит стены.
        half = "отрядом" in rest
        if half:
            rest = [w for w in rest if w != "отрядом"]
        x = y = None
        march_id = None
        if len(rest) >= 2 and rest[0].isdigit() and rest[1].isdigit():
            x, y = int(rest[0]), int(rest[1])
            rest = rest[2:]
        elif len(rest) == 1 and rest[0].isdigit():
            # Одно число — не координаты, а номер рати в «Походах».
            march_id = int(rest[0])
            rest = []
        rest = [w for w in rest if w not in ("всей", "армией")]
        requested = {}
        for i in range(0, len(rest) - 1, 2):
            unit = resolve_unit(rest[i])
            if unit and rest[i + 1].isdigit():
                requested[unit.code] = int(rest[i + 1])
        await try_meet(message, player, x, y, selected=requested or None,
                       full=not requested, march_id=march_id, half=half)
        return True
    return False


async def _cmd_estate(message, player, command, raw, head, parts, vk_id):
    """Владение: карточка, захват, гарнизон."""
    if head == "владение":
        if len(parts) >= 4 and parts[1] == "захват":
            try:
                x, y = int(parts[2]), int(parts[3])
                rest = parts[4:]
                if "всей" in rest or "армией" in rest:
                    await handle_estate_capture(message, player, x, y, full=True)
                elif rest:
                    requested = {}
                    for i in range(0, len(rest) - 1, 2):
                        unit = __import__("game.units", fromlist=["resolve_unit"]).resolve_unit(rest[i])
                        if unit and rest[i + 1].isdigit():
                            requested[unit.code] = int(rest[i + 1])
                    await handle_estate_capture(message, player, x, y, selected=requested)
                else:
                    await handle_estate_capture(message, player, x, y)
            except (ValueError, IndexError):
                await message.answer("Формат: «владение захват X Y пехота 10 обозники 2».")
            return True
        elif len(parts) >= 2 and parts[1] == "гарнизон" and "возврат" in parts[2:]:
            # «владение гарнизон возврат» — отозвать гарнизоны из владений.
            await handle_estate_garrison_return(message, player)
        elif len(parts) >= 4 and parts[1] == "гарнизон":
            try:
                await handle_estate_garrison(message, player, int(parts[-2]), int(parts[-1]))
            except ValueError:
                await message.answer("Формат: «владение гарнизон X Y».")
        elif len(parts) >= 3:
            try:
                await handle_estate_card(message, player, int(parts[-2]), int(parts[-1]))
            except ValueError:
                await message.answer("Формат: «владение X Y».")
        return True
    return False


async def _cmd_market(message, player, command, raw, head, parts, vk_id):
    """Рынок и продажа дани."""
    if command.startswith("рынок выставить "):
        await handle_market_sell(message, player, parts[2:])
        return True
    if command.startswith("рынок купить "):
        await handle_market_buy(message, player, parts[2:])
        return True
    if command.startswith("рынок снять ") or command.startswith("рынок отменить "):
        await handle_market_cancel(message, player, parts[2:])
        return True
    if head == "продать":
        await try_sell_dump(message, player, parts[1:])
        return True
    if head == "дань":
        await try_transfer(message, player, parts)
        return True
    return False


async def _cmd_clan_rally(message, player, command, raw, head, parts, vk_id):
    """Игрок, братчина, сбор, рынок."""
    # «игрок <имя>» — карточка чужого городища по названию города или имени
    # игрока. В беседах команда молчит (см. проверку peer_id выше), в личке
    # ничего не выдаёт сверх того, что видно на карте.
    if parts and parts[0] == "игрок" and len(parts) >= 2:
        query = " ".join(parts[1:])
        target = await db.find_player_by_name(query)
        if not target:
            await message.answer("Не нашёл городища или игрока «{}». Уточни имя.".format(query))
            return True
        if int(target["vk_id"]) == int(vk_id):
            await send_profile(message, player)
            return True
        if target.get("map_x") is None:
            await message.answer("У этого игрока ещё нет города на карте.")
            return True
        await show_city_card(message, player, int(target["map_x"]), int(target["map_y"]))
        return True
    if head == "братчина":
        await handle_clan(message, player, command)
        return True
    if parts and parts[0] == "сбор":
        await handle_rally(message, player, command)
        return True
    if parts and parts[0] == "рынок":
        await send_market_menu(message, player)
        return True
    return False


async def _cmd_far_spot(message, player, command, raw, head, parts, vk_id):
    """Подбор свободной клетки для города."""
    if head == "дальше":
        for _ in range(20):
            x, y = await _pick_free_city_spot()
            result = await db.claim_city_coords(vk_id, x, y)
            if result == "ok":
                await message.answer("📍 Место подобрано: ({}, {})".format(x, y),
                                     keyboard=await kb_main_for(player))
                return True
            if result not in ("city", "estate", "camp", "keep"):
                break
        await message.answer("Свободная клетка не найдена.")
        return True
    return False


async def _cmd_raid_squad(message, player, command, raw, head, parts, vk_id):
    """Грабёж, рабы, налёт и отряд текстом."""
    if parts and parts[0] in ("грабёж", "рабы", "налёт") and len(parts) >= 3 and parts[1].isdigit() and parts[2].isdigit():
        kind = {"грабёж": "rob", "рабы": "slaves", "налёт": "raid"}[parts[0]]
        x, y = int(parts[1]), int(parts[2])
        rest = parts[3:]
        if not rest:
            await show_attack_compose(message, player, x, y, kind)
            return True
        if "всей" in rest or "армией" in rest:
            await try_attack(message, player, x, y, march_kind=kind, full=True)
            return True
        requested = {}
        for i in range(0, len(rest) - 1, 2):
            unit = __import__("game.units", fromlist=["resolve_unit"]).resolve_unit(rest[i])
            if unit and rest[i + 1].isdigit():
                requested[unit.code] = int(rest[i + 1])
        await try_attack(message, player, x, y, requested=requested, march_kind=kind)
        return True
    if parts and parts[0] == "отряд" and len(parts) >= 5:
        try:
            from game import plans as _plans
            x, y = int(parts[1]), int(parts[2])
            # Замысел тем же словом, что и в походе: «отряд 12 34 осадой
            # пехота 10».
            plan, words = _plans.take(parts[3:])
            requested = {}
            for i in range(0, len(words) - 1, 2):
                unit = __import__("game.units", fromlist=["resolve_unit"]).resolve_unit(words[i])
                if unit:
                    requested[unit.code] = int(words[i + 1])
            # Курган и владение — не город: у них своя дорога. Раньше «отряд»
            # уходил прямо в try_attack, а тот знает только город, лагерь и
            # крепость, — на насыпи и на даче игрок читал «Там глушь».
            kurgan = next((row for row in await db.get_discoveries(player["vk_id"])
                           if int(row["x"]) == x and int(row["y"]) == y), None)
            if kurgan:
                await try_expedition(message, player, int(kurgan["tier"]), x, y,
                                     discovery_id=kurgan["id"], selected=requested)
                return True
            if await db.get_estate_at(x, y):
                await handle_estate_capture(message, player, x, y, selected=requested)
                return True
            await try_attack(message, player, x, y, requested=requested,
                             plan=plan or None)
        except (ValueError, IndexError):
            await message.answer("Формат: «отряд X Y пехота 10 обозники 2».")
        return True
    return False


async def _cmd_names(message, player, command, raw, head, parts, vk_id):
    """Ник, переименование и перенос городища."""
    # Ник: «ник Волк» — сразу, «ник» без имени — бот спросит и подождёт ввода.
    if head == "ник":
        from screens.profile import prompt_nick, try_set_nick
        tokens = raw.split()
        # Имя берём из исходного текста (norm() не сохраняет регистр), но только
        # если игрок написал саму команду: кнопка «👤 Сменить имя» тоже
        # нормализуется в «ник», а её слова именем не являются.
        name = (" ".join(tokens[1:]).strip()
                if tokens and norm(tokens[0]) == "ник" else "")
        if not name:
            await prompt_nick(message, player)
            return True
        await try_set_nick(message, player, name)
        return True
    if head == "переименовать":
        if len(parts) < 2:
            await begin_input(message, player, "city_name", "✏ Напиши новое название городища (1–40 символов).", kb_settings())
            return True
        # Имя берём из исходного текста: norm() приводит к нижнему регистру.
        name = " ".join(raw.split()[1:]).strip()
        await db.set_city_name(vk_id, name[:40])
        await message.answer("✏ Городище переименовано в «{}».".format(name[:40]),
                             keyboard=await kb_main_for(player))
        return True
    if head == "перенести":
        if len(parts) < 3 or not parts[1].isdigit() or not parts[2].isdigit():
            await message.answer("Формат: «перенести X Y» — 15 серебра.")
            return True
        x, y = int(parts[1]), int(parts[2])
        if not (0 <= x < worldmap.SIZE and 0 <= y < worldmap.SIZE):
            await message.answer("Координаты вне карты (0–199).")
            return True
        # Особые клетки, на которые селиться нельзя: углы карты, Архикурган,
        # чужие города, владения и лагеря ватаг.
        if x in (0, worldmap.SIZE - 1) and y in (0, worldmap.SIZE - 1):
            await message.answer("Нельзя перенести город в угол карты.")
            return True
        from game.archkurgan import ARCHKURGAN_X, ARCHKURGAN_Y
        if x == ARCHKURGAN_X and y == ARCHKURGAN_Y:
            await message.answer("Там Архикурган.")
            return True
        result = await db.claim_city_coords(vk_id, x, y, silver_cost=15)
        if result == "city":
            await message.answer("Там уже занятая клетка.")
            return True
        if result == "estate":
            await message.answer("Там владение.")
            return True
        if result == "camp":
            await message.answer("Там лагерь ватаги.")
            return True
        if result == "keep":
            await message.answer("Там крепость братчины.")
            return True
        if result == "invalid":
            await message.answer("На эту клетку нельзя перенести городище.")
            return True
        if result == "poor":
            await message.answer("Не хватает серебра: перенос стоит 15.")
            return True
        if result != "ok":
            await message.answer("Городище не перенесено.")
            return True
        await message.answer("🏰 Городище перенесено на ({}, {}).".format(x, y),
                             keyboard=await kb_main_for(player))
        return True
    return False


async def _cmd_unit_button(message, player, command, raw, head, parts, vk_id):
    """Кнопки родов войск на экране найма."""
    # Кнопки экрана «Найм» подписаны родами войск: тап по «Пехоте», равно как
    # и короткая команда («птицы», «обоз», «лекари»), открывает карточку рода —
    # оттуда и найм. Строгое совпадение, чтобы свободный текст не перехватывать.
    if command:
        from game.units import resolve_unit_button
        _unit = resolve_unit_button(command)
        if _unit:
            await send_unit_card(message, player, _unit.code)
            return True
    return False


# Порядок важен: как в исходной цепочке _route_message.
_ROUTE_HANDLERS = [
    _cmd_digest_expand,
    _cmd_dismiss_all,
    _cmd_top_level,
    _cmd_estates_page,
    _cmd_heroes,
    _cmd_bonuses_artefacts,
    _cmd_marches_intercept,
    _cmd_research_page,
    _cmd_caravan,
    _cmd_clear_notifications,
    _cmd_input_journal,
    _cmd_input_clan_create,
    _cmd_input_keep_found,
    _cmd_input_campaign_target,
    _cmd_input_keep_coords,
    _cmd_input_city_name,
    _cmd_input_nick,
    _cmd_input_dismiss,
    _cmd_build_digit,
    _cmd_kurgans,
    _cmd_map,
    _cmd_expedition,
    _cmd_estate_speedup,
    _cmd_garrisons,
    _cmd_scrolls,
    _cmd_build_hire,
    _cmd_research_full,
    _cmd_patrol_spy,
    _cmd_reinforce_meet,
    _cmd_estate,
    _cmd_market,
    _cmd_clan_rally,
    _cmd_far_spot,
    _cmd_raid_squad,
    _cmd_names,
    _cmd_unit_button,
]


async def _route_message(message):
    raw = (message.text or "").strip()
    command = norm(raw)
    vk_id = int(message.from_id)
    # Беседа ВК (мультипользовательский чат): peer_id = 2000000000 + id чата.
    # В беседах бот молчит: любые ответы там раздают чужие координаты и войско
    # бесплатно («игрок X») и создают шум. Игра ведётся только в личке.
    peer_id = int(getattr(message, "peer_id", 0) or 0)
    if peer_id >= 2000000000:
        return
    # Игрок написал сам — если VK раньше отказывал ему в сообщениях, пробуем
    # снова: закрытые сообщения часто открывают обратно, и молчать вечно нельзя.
    await clear_notify_mute(vk_id)
    player = await db.get_player(vk_id)
    # Новый игрок: стартует по ЛЮБОМУ сообщению, даже стикеру без текста.
    # Координаты назначаем сразу, имя городища — следующим сообщением.
    if player is None:
        for _ in range(20):
            x, y = await _pick_free_city_spot()
            if await db.create_player(vk_id, "Игрок", "polyane", x=x, y=y):
                break
        else:
            await message.answer("Свободная клетка не найдена.")
            return
        await message.answer(
            ("🏰 Добро пожаловать в «Племена Руси»!\n\n"
             "Ты основал городище в ({};{}). Казна и войско уже ждут тебя.\n\n"
             "Дай городищу имя — напиши его, например «Китеж».\n"
             "Или напиши «дальше», чтобы осталось «Новое городище».")
            .format(x, y),
            keyboard=kb_main())
        await db.set_menu(vk_id, "input:city_name")
        return
    if not raw:
        # Стикеры и вложения существующих игроков игнорируем.
        return
    if command and command[0].isdigit():
        match = re.match(r"^(\d+)(?:\s|$)", command)
        if match:
            command = match.group(1)
    fresh, ev = await tick.collect(_as_dict(player))
    player = _as_dict(fresh)
    # Квесты засчитываются в tick.collect; здесь только уведомляем. Текст
    # один на все пути вести (`quests.completed_text`): если амбары полны, он
    # говорит, сколько награды не уместилось.
    for q in ev.get("quests", []):
        await message.answer(quests.completed_text(q))
    if ev.get("quests"):
        nxt = quests.current_task(player.get("quest_step") or 0)
        if nxt:
            await message.answer("📋 Следующее поручение: {}\n💡 {}".format(nxt["title"], nxt["hint"]))
        else:
            await message.answer("📜 Все поручения выполнены.")
    # Рать, которой не заплатили, расходится прямо в тике; здесь — весть о ней
    # (текст один с фоновым задачником — `tick.desertion_text`), с мерой
    # недоплаты — верностью рати.
    loyalty_step = ev.get("loyalty") or {}
    if ev.get("deserted"):
        await message.answer(tick.desertion_text(ev["deserted"],
                                                ev.get("deserted_gold") or 0,
                                                ev.get("deserted_loyalty")))
    # Верность сменила ступень — об этом говорится один раз, а не на каждом
    # очке (текст — `game.loyalty.loyalty_news`).
    news = loyalty_news(loyalty_step.get("old", 0), loyalty_step.get("new", 0))
    if news:
        await message.answer(news)
    # Знамёна засчитываются в tick.collect; здесь только объявляем новые.
    for btitle in ev.get("banners", []):
        await message.answer("🏳 Получено знамя: «{}»!".format(btitle))
    # Экспедиция могла завершиться прямо в этом тике (например, атака всей
    # армией по кургану): показываем отчёт, иначе фоновый задачник его уже
    # не вернёт (миссия забрана атомарно).
    if ev.get("expedition"):
        from game.kurgans import format_report
        await message.answer(format_report(ev["expedition"]))

    parts = command.split()
    # Первое слово команды. У пустого ввода (пробелы, перевод строки, невидимые
    # знаки) parts пустой — раньше `parts[0]` в ветках ниже роняло обработчик
    # с IndexError, и игрок вместо «Не понял команду» получал внутреннюю ошибку.
    head = parts[0] if parts else ""

    for handler in _ROUTE_HANDLERS:
        if await handler(message, player, command, raw, head, parts, vk_id):
            return True
    await message.answer("Не понял команду.")


class _SplitAnswers:
    """Обёртка сообщения: длинный ответ уезжает несколькими сообщениями.

    Зачем обёртка, а не правка экранов. ВК не принимает сообщение длиннее 4096
    знаков — игрок не увидит НИЧЕГО вместо части, — а списки растут вместе с
    делами игрока: у владельца 44 владений экран «🏞 Владения» весит 3843 знака,
    то есть был в двух шагах от молчания, и дальше только длиннее. Резать
    каждый экран по отдельности бессмысленно: экранов три десятка, а новый
    забудут. Поэтому режем на входе: любой ответ длиннее лимита уходит частями
    по строкам, клавиатура едет с последней частью.
    """

    def __init__(self, message):
        self._message = message

    def __getattr__(self, name):
        return getattr(self._message, name)

    async def answer(self, text="", **kwargs):
        from game import textfmt
        parts = textfmt.split_message(text or "")
        for i, part in enumerate(parts):
            last = i == len(parts) - 1
            if last:
                await self._message.answer(part, **kwargs)
            else:
                rest = {k: v for k, v in kwargs.items() if k != "keyboard"}
                await self._message.answer(part, **rest)


async def dispatcher(message):
    wrapped = _SplitAnswers(message)
    try:
        await route_message(wrapped)
    except Exception:
        log.exception("handler error from %s", getattr(message, "from_id", "unknown"))
        try:
            await wrapped.answer(config.NOTIFY_FAILED_TEXT)
        except Exception:
            log.exception("failed to send error notice")


