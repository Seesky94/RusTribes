"""Экран профиля игрока (главное меню)."""

import db
from game import tick
from game.sciences import SCIENCES
from game.nations import NATIONS
from game.buildings import city_storage_cap
from screens.common import (
    RES_TITLES, RES_ORDER, EMOJI, city_of, _as_dict, kb_main,
)


def progress_line(rating):
    from game.ranks import progress_line as _progress_line
    return _progress_line(rating)


async def send_profile(message, player):
    player = _as_dict(player)
    from game.ranks import compute_rating, title_for
    levels = await db.get_levels(player["vk_id"])
    army = await db.get_army(player["vk_id"])
    learned = await db.get_sciences(player["vk_id"])
    estates = await db.get_estates(player["vk_id"])
    rating = compute_rating(player, levels, learned, estates)
    pop = tick.population(levels, player.get("population_debt", 0) or 0)
    # Атака и оборона — тем же расчётом, что бой, карточка города и экран
    # «Армия»: реликвии, знамёна, волхвы и витязи в ударе; стены и чужая
    # подмога — в обороне (`game.raids.city_attack`/`city_defense`).
    from game.raids import city_attack, city_defense
    attack = (await city_attack(player["vk_id"]))["power"]
    city = await city_defense(player["vk_id"], player.get("map_x"), player.get("map_y"))
    defense = city["power"]
    nation = NATIONS.get(player.get("nation"), {})
    city_level = levels.get("gorodishe", {}).get("level", 0)
    # Амбары — со всей наукой («Житница»): то же число, до которого копит тик.
    capacity = city_storage_cap(levels, learned)
    artefacts = await db.get_artefacts(player["vk_id"])
    lines = [
        "🌾 🏰 {} — координаты ({};{})".format(city_of(player), player.get("map_x", "?"), player.get("map_y", "?")),
        "👤 {}, племя «{}» — {}".format(player.get("name", "Игрок"), nation.get("title", "народ"), title_for(rating)),
        "──────────────────────",
    ]
    # Тот же расчёт, что и в тике: науки, артефакты, свитки, знамёна, сезон,
    # биом и владения — чтобы приход на экране совпадал с реальной добычей.
    from game import scrolls as sc_mod
    from game.banners import banner_effects as _banner_eff
    from game.estates import estate_income
    beff = _banner_eff(await db.get_banners(player["vk_id"]))
    amult = await tick.artefact_prod_mult(player["vk_id"])
    smult = await sc_mod.harvest_mult(player["vk_id"])
    from game import decrees as _decrees
    dmult = _decrees.prod_mult(await _decrees.active(player["vk_id"]))
    map_y = player.get("map_y") or 100
    own_cells = {(g.get("x"), g.get("y")) for g in await db.get_own_garrisons(player["vk_id"])}
    income = tick.production_per_hour(
        levels, player["nation"], learned,
        artefact_mult=amult, scroll_mult=smult, banner_mult=beff["production"],
        decree_mult=dmult,
        biome_y=map_y,
        estates=estate_income(await db.get_estates(player["vk_id"]), garrison_cells=own_cells))
    expense = tick.upkeep_per_hour(army, learned)
    # Рать вне города тоже ест и получает жалование — половину: профиль должен
    # показывать тот же расход, что уходит из казны в тике (game/tick.py).
    busy = await db.get_army_busy(player["vk_id"])
    for res_code, per_hour in tick.outside_upkeep_per_hour(busy, learned).items():
        expense[res_code] = round(expense.get(res_code, 0) + per_hour, 2)
    # Налог с населения — часть прихода золота: в казну он капает одним
    # потоком с добычей, значит и на экране должен быть в плюсе золота.
    tax_show = tick.tax_gold_per_hour(levels, player.get("population_debt", 0) or 0)
    if tax_show > 0:
        tax_show *= (tick.prod_multiplier("gold", learned) * amult * smult
                     * dmult * beff["production"] * tick.resource_multiplier("gold"))
        tax_show *= tick.biome_bonus("gold", map_y)
    income["gold"] = income.get("gold", 0) + tax_show
    for res in RES_ORDER:
        inc = income.get(res, 0)
        out = expense.get(res, 0)
        suffix = " ({})/ч".format(" ".join(filter(None, ["+{}".format(round(inc, 1)) if inc else "", "−{}".format(round(out, 1)) if out else ""]))) if inc or out else ""
        lines.append("{} {}: {}{}".format(EMOJI.get(res, "•"), RES_TITLES[res], player.get(res, 0), suffix))
    # Крепость братчины учит всю братчину: та же прибавка Книжной палаты, что и
    # в тике (game/tick.py) — иначе профиль обещал бы меньше, чем капает.
    keep_science = (await db.keep_bonuses(player["vk_id"]))["science"]
    science_rate = (tick.science_per_hour(levels, learned) * beff["science"]
                    * (1 + keep_science))
    lines.append("🧠 Наука: {} (+{}/ч)".format(round(player.get("science_points", 0) or 0, 1), round(science_rate, 2)))
    # Верность рати — та же мера недоплаты, что двигает уход войска
    # (`game/loyalty`): держим её рядом с расходом, который её и снимает.
    from game import loyalty as _loyal
    if sum(army.values()) + sum(busy.values()):
        lines.append("🤝 Верность рати: {}".format(
            _loyal.loyalty_text(_loyal.from_player(player))))
    # Предупреждения о дефиците еды и жалования.
    warnings = []
    grain_deficit = round(expense.get("grain", 0) - income.get("grain", 0), 1)
    if grain_deficit > 0:
        warnings.append("🍞 Еды не хватает (−{}/ч): запасы зерна иссякают.".format(grain_deficit))
    # Налог уже в income["gold"] — считаем дефицит жалования от всего прихода золота.
    gold_inc = income.get("gold", 0)
    gold_deficit = round(expense.get("gold", 0) - gold_inc, 1)
    if gold_deficit > 0:
        warnings.append("💰 Жалование не покрывается (−{}/ч): войско начнёт уходить.".format(gold_deficit))
    if warnings:
        lines.append("⚠ " + "\n⚠ ".join(warnings))
    lines.append("──────────────────────")
    defense_note = " (с подмогой)" if city["help_warriors"] else ""
    lines.append("⚔ Сила атаки: {}\n🛡 Оборона: {}{}\n👥 Войско: {}\n🏞 Владений: {}".format(
        attack, defense, defense_note, sum(army.values()), len(estates)))
    lines.append("👥 Население: {}/{}\n🌾 Амбары: {}".format(pop, tick.population_capacity(levels), capacity))
    lines.append("📖 Знаний: {}/{}".format(len(learned), len(SCIENCES)))
    research = await db.get_research(player["vk_id"])
    if research:
        from screens.common import fmt_duration
        from game.sciences import SCIENCE_BY_CODE
        _sci = SCIENCE_BY_CODE.get(research["code"])
        _left = max(0, int(research["ready_at"]) - int(__import__("time").time()))
        lines.append("📜 Изучается: {} — осталось {}".format(
            _sci.title if _sci else research["code"], fmt_duration(_left)))
    # Артефакты свёрнуты в одну строку: подробности и эффекты — в разделе
    # «⚡ Бонусы» (и по команде «артефакты»). Подсказки про кнопку здесь нет:
    # кнопки артефактов под профилем не было, и обещание вело в пустоту.
    artefact_total = sum(artefacts.values()) if artefacts else 0
    lines.append("🧿 Артефакты: {}".format("{} шт.".format(artefact_total) if artefact_total else "нет"))
    # Именные витязи: строка в профиле.
    heroes = await db.get_heroes(player["vk_id"])
    if heroes:
        from game.heroes import HEROES as _HERO_LIST
        lines.append("⚔ Дружина: {}/{} витязей".format(len(heroes), len(_HERO_LIST)))
    lines.append("⭐ Рейтинг: {} ({})".format(rating, progress_line(rating)))
    lines.append("🏛 Городище: ур. {}".format(city_level))
    from game.scrolls import SCROLL_BY_CODE as _SBC, time_left as _scroll_time
    _buffs = await db.get_active_buffs(player["vk_id"])
    if _buffs:
        for _code, _until in _buffs.items():
            _s = _SBC.get(_code)
            if _s:
                lines.append("📜 {}: {}".format(_s.title, _scroll_time(_until)))
    else:
        lines.append("📜 Свитки: нет")
    lines.append("──────────────────────")
    await message.answer("\n".join(lines), keyboard=kb_main())


# Игровой ник: имя игрока, отдельно от названия городища. Городов на карте
# много и названия у них повторяются, а ник — это подпись в боях, братчине,
# дипломатии и рейтинге, поэтому он один на всех.
NICK_MIN, NICK_MAX = 2, 20


def clean_nick(raw: str) -> str:
    """Ник из свободного текста: без лишних пробелов по краям и внутри."""
    return " ".join((raw or "").split())


def nick_problem(name: str) -> str | None:
    """Что не так с ником, или None, если он годится."""
    if len(name) < NICK_MIN:
        return "Имя коротковато: нужно от {} до {} знаков.".format(NICK_MIN, NICK_MAX)
    if len(name) > NICK_MAX:
        return "Имя длинновато: уложись в {} знаков.".format(NICK_MAX)
    if not any(ch.isalpha() for ch in name):
        return "В имени нужна хотя бы одна буква — одним цифрам дружина не поверит."
    return None


async def prompt_nick(message, player) -> None:
    """Спросить ник и ждать ввода (как переименование города)."""
    from screens.clan import begin_input
    from screens.common import kb_settings
    await begin_input(
        message, player, "nick",
        "👤 Как тебя звать? Напиши имя ({}–{} знаков) — им подписаны твои рати, "
        "братчина и место в рейтинге.".format(NICK_MIN, NICK_MAX),
        kb_settings())


async def try_set_nick(message, player, raw: str) -> None:
    """Сменить ник игрока: «ник <имя>» или ответ на запрос «Как тебя звать?».

    Отказ оставляет экран ввода открытым: игрок может сразу написать другое
    имя, а не искать команду заново.
    """
    vk_id = int(player["vk_id"])
    name = clean_nick(raw)
    current = clean_nick(player.get("name") or "")
    problem = nick_problem(name)
    if problem:
        await message.answer(problem)
        await prompt_nick(message, player)
        return
    if name == current:
        # Ничего не меняем (но другой регистр — это другая запись имени).
        await db.set_menu(vk_id, "main")
        await message.answer("👤 Ты и так «{}».".format(current), keyboard=kb_main())
        return
    if await db.name_taken(name, vk_id):
        await message.answer(
            "Имя «{}» уже занято другим игроком — выбери другое.".format(name))
        await prompt_nick(message, player)
        return
    await db.set_player_name(vk_id, name)
    await db.set_menu(vk_id, "main")
    await message.answer("👤 Теперь тебя звать «{}».".format(name))
    await send_profile(message, _as_dict(await db.get_player(vk_id)))