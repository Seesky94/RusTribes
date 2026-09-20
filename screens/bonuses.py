# -*- coding: utf-8 -*-
"""Экран «⚡ Бонусы»: все активные усиления игрока одним длинным списком.

Разделы: артефакты, свитки, наука, знамёна, воеводы (витязи), двор волхвов
и война с братчиной. Показываются только реально работающие бонусы.
"""

import config
import db
from game.artefacts import ARTEFACTS, ARTEFACT_BY_CODE, artefact_bonuses
from game.banners import BANNER_BY_CODE, banner_effects
from game.scrolls import SCROLL_BY_CODE, time_left as _scroll_left
from game.heroes import HEROES, HERO_BY_CODE
from game.sciences import SCIENCES
from game.nations import NATIONS
from game.buildings import NATION_PROD_BONUS
from game.units import NATION_UNIT_DISCOUNT
from game.textfmt import headed

_SEP = "─" * 22

_SLOT_TITLE = {
    "melee": "пехоты", "cavalry": "конницы", "ranged": "стрелков",
    "flying": "ловчих птиц", "healer": "целителей", "caster": "жрецов",
    "mercenary": "наёмников", "carrier": "обозников",
}

_RES_TITLES = {"grain": "Еда", "wood": "Дерево", "stone": "Камень",
               "iron": "Железо", "gold": "Золото"}

_SLOT_NOM = {
    "melee": "Пехота", "cavalry": "Конница", "ranged": "Стрелки",
    "flying": "Ловчие птицы", "healer": "Целители", "caster": "Жрецы",
    "mercenary": "Наёмники", "carrier": "Обозники",
}


def _block(head: str, parts: list) -> str:
    """Усиления под заголовком столбиком: одной строкой они уезжают вправо.

    Экран — сплошной перечень бонусов, и раньше они шли через «· » в одну
    строку: на верхних уровнях стены или знамён такая строка не читалась.
    """
    return headed(head, parts, indent="    ")


def _pct(mult: float) -> str:
    """«+15%» / «−44%» из множителя (mult 1.15 → +15%)."""
    v = (mult - 1.0) * 100
    return "{}{:.0f}%".format("+" if v >= 0 else "−", abs(v))


def _pct_f(v: float) -> str:
    """«+3%» / «+1.5%» из доли (0.03 → +3%, 0.015 → +1.5%)."""
    p = v * 100
    if abs(p - round(p)) < 1e-9:
        return "{}{:.0f}%".format("+" if p >= 0 else "−", abs(p))
    return "{}{:.1f}%".format("+" if p >= 0 else "−", abs(p))


async def send_bonuses_menu(message, player):
    vk_id = player["vk_id"]
    learned = set(await db.get_sciences(vk_id))
    lines = ["⚡ Бонусы", ""]

    # ─── 🌾 Племя ───
    nation_key = player["nation"] or ""
    nat = NATIONS.get(nation_key, {})
    if nat:
        lines.append("{} Племя — {}:".format(nat.get("emoji", "🌾"), nat["title"]))
        prod_parts = []
        for res, mult in NATION_PROD_BONUS.get(nation_key, {}).items():
            title = _RES_TITLES.get(res, res)
            prod_parts.append("{} {}".format(title, _pct_f(mult - 1.0)))
        if prod_parts:
            lines.append(_block("  💰 Добыча:", prod_parts))
        unit_parts = []
        for slot, disc in NATION_UNIT_DISCOUNT.get(nation_key, {}).items():
            unit_parts.append("{} на {:.0f}% дешевле в найме".format(_SLOT_NOM.get(slot, slot), abs(disc - 1.0) * 100))
        if unit_parts:
            lines.append(_block("  🐎 Войско:", unit_parts))
        if not (prod_parts or unit_parts):
            lines.append("  Нет особых бонусов.")
        lines.append(_SEP)

    # ─── 🧿 Артефакты ───
    # Считаем только существующие в игре коды — устаревшие записи не должны
    # раздувать счётчик (заголовок обязан совпадать со списком ниже).
    artefacts = await db.get_artefacts(vk_id)
    artefacts = {code: n for code, n in artefacts.items() if code in ARTEFACT_BY_CODE}
    count = sum(artefacts.values())
    lines.append("🧿 Артефакты ({}):".format(count))
    if artefacts:
        for a in ARTEFACTS:
            n = artefacts.get(a.code, 0)
            if n:
                lines.append("  • {} ×{} — {}".format(a.title, n, a.desc))
        b = artefact_bonuses(artefacts)
        parts = []
        if b["attack"] != 1.0:
            parts.append("⚔ Атака {}".format(_pct(b["attack"])))
        if b["defense"] != 1.0:
            parts.append("🛡 Оборона {}".format(_pct(b["defense"])))
        if b["carry"] != 1.0:
            parts.append("📦 Обоз {}".format(_pct(b["carry"])))
        if b["prod"] != 1.0:
            parts.append("💰 Добыча {}".format(_pct(b["prod"])))
        if parts:
            lines.append(_block("  Итого:", parts))
    else:
        lines.append("  Нет — находятся в экспедициях к курганам.")
    lines.append(_SEP)

    # ─── 📜 Свитки ───
    buffs = await db.get_active_buffs(vk_id)
    buffs = {code: until for code, until in buffs.items() if code in SCROLL_BY_CODE}
    lines.append("📜 Свитки ({}):".format(len(buffs)))
    if buffs:
        for code, until in buffs.items():
            s = SCROLL_BY_CODE.get(code)
            if s:
                lines.append("  • {} — {} ({})".format(s.title, s.desc, _scroll_left(until)))
    else:
        lines.append("  Нет активных — «свитки» в меню.")
    lines.append(_SEP)

    # ─── 🏛 Наука ───
    known_sciences = {s.code for s in SCIENCES}
    learned = {code for code in learned if code in known_sciences}
    lines.append("🏛 Наука (изучено {}):".format(len(learned)))
    from game.sciences import (
        prod_multiplier, attack_multiplier, cavalry_attack_multiplier,
        defense_multiplier, health_multiplier, science_rate_multiplier,
        march_multiplier, storage_multiplier, population_recovery_multiplier,
        sell_gain_multiplier, antispy_multiplier, spy_resistance,
    )
    prod_parts = []
    for res, title in _RES_TITLES.items():
        m = prod_multiplier(res, learned)
        if m != 1.0:
            prod_parts.append("{} {}".format(title, _pct(m)))
    if "solevarenie" in learned:
        prod_parts.append("🧂 Серебро варниц +50%")
    if prod_parts:
        lines.append(_block("  💰 Добыча:", prod_parts))
    war_parts = []
    am = attack_multiplier(learned)
    if am != 1.0:
        war_parts.append("⚔ Атака {}".format(_pct(am)))
    if "konnoe" in learned:
        war_parts.append("🐎 Конница +15%")
    dm = defense_multiplier(learned)
    if dm != 1.0:
        war_parts.append("🛡 Оборона {}".format(_pct(dm)))
    if health_multiplier(learned) != 1.0:
        war_parts.append("❤ Здоровье +10%")
    if "taran" in learned:
        war_parts.append("🗡 Таран бьёт на четверть сильнее")
    if "vityazhiy" in learned:
        war_parts.append("🎖 Ранение витязя короче на четверть, выкуп дешевле на четверть")
    if war_parts:
        lines.append(_block("  🛡 Бой:", war_parts))
    misc_parts = []
    sm = science_rate_multiplier(learned)
    if sm != 1.0:
        misc_parts.append("🧠 Наука {}".format(_pct(sm)))
    mm = march_multiplier(learned)
    if mm != 1.0:
        misc_parts.append("🚩 Марши {}".format(_pct(mm)))
    if storage_multiplier(learned) != 1.0:
        misc_parts.append("🌾 Амбары +20%")
    if population_recovery_multiplier(learned) != 1.0:
        misc_parts.append("👥 Полон возвращается на 50% быстрее")
    if sell_gain_multiplier(learned) != 1.0:
        misc_parts.append("💰 Продажа +20%")
    if "osadnoe" in learned:
        misc_parts.append("🧂 Грабёж +10%")
    if "oboznoe" in learned:
        misc_parts.append("📦 Грузоподъёмность рати +25%")
    if "urochnoe" in learned:
        misc_parts.append("💰 Жалование −15%")
    if "gostiny" in learned:
        misc_parts.append("🛒 На бросовой продаже теряешь вдвое меньше золота")
    if "myto" in learned:
        misc_parts.append("🛃 Пошлина с чужой добычи, что прошла мимо твоих земель")
    if misc_parts:
        lines.append(_block("  📦 Прочее:", misc_parts))
    spy_parts = []
    if antispy_multiplier(learned) != 1.0:
        spy_parts.append("🗝 Тайная служба сильнее на 30%")
    if spy_resistance(learned) != 1.0:
        spy_parts.append("🕵 свои лазутчики попадаются реже на 25%")
    if "yasnoglazie" in learned:
        spy_parts.append("🔍 доклады о чужом войске вдвое точнее")
    if "nabat" in learned:
        spy_parts.append("🔭 Дозор видит чужую рать в полтора раза дальше")
    if "lozhny_sled" in learned:
        spy_parts.append("🎭 Чужие доклады о твоём городе на треть неточнее")
    if "dvoynoy_agent" in learned:
        spy_parts.append("👁 Узнаёшь, чьи лазутчики ходили к тебе")
    if spy_parts:
        lines.append(_block("  🕵 Разведка и тайная служба:", spy_parts))
    if not (prod_parts or war_parts or misc_parts or spy_parts):
        lines.append("  Нет изученных — «исследования» в меню.")
    lines.append(_SEP)

    # ─── 🏳 Знамёна ───
    have_banners = set(await db.get_banners(vk_id)) & set(BANNER_BY_CODE)
    lines.append("🏳 Знамёна ({}):".format(len(have_banners)))
    if have_banners:
        for code in [b["code"] for b in BANNER_BY_CODE.values()]:
            if code not in have_banners:
                continue
            b = BANNER_BY_CODE.get(code)
            if b:
                bonus_txt = []
                for key, val in b.get("bonus", {}).items():
                    label = {"attack": "⚔ Атака", "defense": "🛡 Оборона",
                             "science": "🧠 Наука", "production": "💰 Добыча"}.get(key, key)
                    bonus_txt.append("{} {}".format(label, _pct_f(val)))
                lines.append(_block("  • {}:".format(b["title"]), bonus_txt))
        be = banner_effects(have_banners)
        parts = []
        if be["attack"] != 1.0:
            parts.append("⚔ Атака {}".format(_pct(be["attack"])))
        if be["defense"] != 1.0:
            parts.append("🛡 Оборона {}".format(_pct(be["defense"])))
        if be["science"] != 1.0:
            parts.append("🧠 Наука {}".format(_pct(be["science"])))
        if be["production"] != 1.0:
            parts.append("💰 Добыча {}".format(_pct(be["production"])))
        if parts:
            lines.append(_block("  Итого:", parts))
    else:
        lines.append("  Нет — открываются подвигами («знамёна»).")
    lines.append(_SEP)

    # ─── ⚔ Воеводы (витязи) ───
    heroes = await db.get_heroes(vk_id)
    hero_codes = {h["code"] for h in heroes if h["code"] in HERO_BY_CODE}
    lines.append("⚔ Воеводы ({}):".format(len(hero_codes)))
    if hero_codes:
        for h in HEROES:
            if h["code"] not in hero_codes:
                continue
            cfg = h
            cfg = HERO_BY_CODE.get(h["code"])
            if not cfg:
                continue
            slot = _SLOT_TITLE.get(cfg["slot"], cfg["slot"])
            bonus_txt = []
            for key, val in cfg.get("bonus", {}).items():
                if key == "attack":
                    bonus_txt.append("⚔ Атака {} {}".format(slot, _pct_f(val)))
                elif key == "defense":
                    bonus_txt.append("🛡 Оборона {} {}".format(slot, _pct_f(val)))
                elif key == "heal":
                    bonus_txt.append("❤ Лечение {}".format(_pct_f(val)))
                elif key == "caster":
                    bonus_txt.append("🕯 Жрецы {}".format(_pct_f(val)))
                elif key == "carry":
                    bonus_txt.append("📦 Обоз {}".format(_pct_f(val)))
            if bonus_txt:
                lines.append(_block("  • {}:".format(cfg["title"]), bonus_txt))
    else:
        lines.append("  Нет — открываются победами в боях («витязи»).")
    lines.append(_SEP)

    # ─── 🕯 Двор волхвов ───
    levels = await db.get_levels(vk_id)
    vol = levels.get("dvor_volkhvov", {}).get("level", 0)
    if vol:
        from game.buildings import volkhvy_buffs
        vb = volkhvy_buffs(vol)
        parts = []
        if vb["attack"]:
            parts.append("⚔ Атака {}".format(_pct_f(vb["attack"])))
        if vb["health"]:
            parts.append("❤ Здоровье {}".format(_pct_f(vb["health"])))
        if vb["armor"]:
            parts.append("🛡 Броня +{}".format(vb["armor"]))
        lines.append("🕯 Двор волхвов (ур. {}):".format(vol))
        lines.append(_block("  Усиления:", parts) if parts else "  Усилений нет.")
        lines.append(_SEP)

    # ─── 🔥 Война ───
    member = await db.get_member_clan(vk_id)
    if member:
        wars = await db.get_clan_wars(member["id"])
        if wars:
            lines.append("🔥 Война с братчиной:")
            for w in wars:
                lines.append("  • «{}» — ⚔ атака ×{}".format(w["name"], config.WAR_ATTACK_BONUS))
            lines.append(_SEP)

    await message.answer("\n".join(lines))
    await db.set_menu(vk_id, "bonuses")