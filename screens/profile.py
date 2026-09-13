"""Экран профиля игрока (главное меню)."""

import db
from game import tick
from game.sciences import SCIENCES
from game.nations import NATIONS
from game.buildings import storage_cap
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
    rating = compute_rating(player, levels, learned)
    pop = tick.population(levels, player.get("population_debt", 0) or 0)
    attack = __import__("game.estates", fromlist=["attack_power"]).attack_power(army, learned)
    defense = __import__("game.raids", fromlist=["defense_power"]).defense_power(army, levels.get("chastokol", {}).get("level", 0), learned=learned)
    nation = NATIONS.get(player.get("nation"), {})
    city_level = levels.get("gorodishe", {}).get("level", 0)
    capacity = storage_cap(levels.get("kleti", {}).get("level", 0))
    estates = await db.get_estates(player["vk_id"])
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
    map_y = player.get("map_y") or 100
    income = tick.production_per_hour(
        levels, player["nation"], learned,
        artefact_mult=amult, scroll_mult=smult, banner_mult=beff["production"],
        biome_y=map_y, estates=estate_income(await db.get_estates(player["vk_id"])))
    expense = tick.upkeep_per_hour(army)
    # Налог с населения — часть прихода золота: в казну он капает одним
    # потоком с добычей, значит и на экране должен быть в плюсе золота.
    tax_show = tick.tax_gold_per_hour(levels, player.get("population_debt", 0) or 0)
    if tax_show > 0:
        tax_show *= (tick.prod_multiplier("gold", learned) * amult * smult
                     * beff["production"] * tick.resource_multiplier("gold"))
        tax_show *= tick.biome_bonus("gold", map_y)
    income["gold"] = income.get("gold", 0) + tax_show
    for res in RES_ORDER:
        inc = income.get(res, 0)
        out = expense.get(res, 0)
        suffix = " ({})/ч".format(" ".join(filter(None, ["+{}".format(round(inc, 1)) if inc else "", "−{}".format(round(out, 1)) if out else ""]))) if inc or out else ""
        lines.append("{} {}: {}{}".format(EMOJI.get(res, "•"), RES_TITLES[res], player.get(res, 0), suffix))
    science_rate = tick.science_per_hour(levels, learned) * beff["science"]
    lines.append("🧠 Наука: {} (+{}/ч)".format(round(player.get("science_points", 0) or 0, 1), round(science_rate, 2)))
    # Предупреждения о дефиците еды и жалования.
    warnings = []
    grain_deficit = round(expense.get("grain", 0) - income.get("grain", 0), 1)
    if grain_deficit > 0:
        warnings.append("🍞 Еды не хватает (−{}/ч): запасы зерна иссякают. Улучши Мельницу или распусти лишнее войско.".format(grain_deficit))
    # Налог уже в income["gold"] — считаем дефицит жалования от всего прихода золота.
    gold_inc = income.get("gold", 0)
    gold_deficit = round(expense.get("gold", 0) - gold_inc, 1)
    if gold_deficit > 0:
        warnings.append("💰 Жалование не покрывается (−{}/ч): казна иссякает. Открой Золотой прииск или распусти лишнее войско.".format(gold_deficit))
    if warnings:
        lines.append("⚠ " + "\n⚠ ".join(warnings))
    lines.append("──────────────────────")
    lines.append("⚔ Войско: {} | 🛡 Оборона: {} | 🏞 Владений: {}".format(sum(army.values()), round(defense), len(estates)))
    lines.append("👥 Население: {}/{} | 🌾 Амбары: {}".format(pop, tick.population_capacity(levels), capacity))
    lines.append("📖 Знаний: {}/{}".format(len(learned), len(SCIENCES)))
    research = await db.get_research(player["vk_id"])
    if research:
        from screens.common import fmt_duration
        from game.sciences import SCIENCE_BY_CODE
        _sci = SCIENCE_BY_CODE.get(research["code"])
        _left = max(0, int(research["ready_at"]) - int(__import__("time").time()))
        lines.append("📜 Изучается: {} — осталось {}".format(
            _sci.title if _sci else research["code"], fmt_duration(_left)))
    # Артефакты свёрнуты в одну строку — подробности и эффекты под
    # инлайн-кнопкой «🧿 Артефакты» (отправляется сразу после профиля).
    artefact_total = sum(artefacts.values()) if artefacts else 0
    lines.append("🧿 Артефакты: {}".format("{} шт.".format(artefact_total) if artefact_total else "нет · кнопка ниже"))
    # Именные витязи: строка в профиле.
    heroes = await db.get_heroes(player["vk_id"])
    if heroes:
        from game.heroes import HEROES as _HERO_LIST
        lines.append("⚔ Дружина: {}/{} витязей · «витязи»".format(len(heroes), len(_HERO_LIST)))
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