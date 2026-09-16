"""Экран Знамён рати: коллекция полученных стягов и их бонусы."""

from vkbottle import Keyboard, Text

import db
from game.banners import BANNERS, banner_effects
from game.textfmt import headed

# Русские названия статов бафов (внутренние коды — attack/defense/science/production).
BONUS_TITLES = {"attack": "атака", "defense": "оборона", "science": "наука", "production": "добыча"}


async def send_banners_screen(message, player):
    vk_id = player["vk_id"]
    earned_codes = await db.get_banners(vk_id)
    effects = banner_effects(earned_codes)

    lines = ["🏳 Знамёна рати — получено: {}/{}".format(len(earned_codes), len(BANNERS))]

    bonus_parts = []
    if effects["attack"] > 1.0:
        bonus_parts.append("атака +{}%".format(int((effects["attack"] - 1) * 100)))
    if effects["defense"] > 1.0:
        bonus_parts.append("оборона +{}%".format(int((effects["defense"] - 1) * 100)))
    if effects["science"] > 1.0:
        bonus_parts.append("наука +{}%".format(int((effects["science"] - 1) * 100)))
    if effects["production"] > 1.0:
        bonus_parts.append("добыча +{}%".format(int((effects["production"] - 1) * 100)))
    if bonus_parts:
        # Усиления — столбиком: одной строкой перечень уезжает вправо.
        lines.append(headed("⚡ Бонусы:", bonus_parts))
    else:
        lines.append("⚡ Пока нет бонусов")
    lines.append("")

    estates = await db.get_estates(vk_id)
    from game.ranks import compute_rating
    levels = await db.get_levels(vk_id)
    army = await db.get_army(vk_id)
    learned = await db.get_sciences(vk_id)
    rating = compute_rating(player, levels, learned)
    stats = _gather_stats(player, len(estates), army, rating)

    for b in BANNERS:
        if b["code"] in earned_codes:
            lines.append("✅ {} — {}".format(b["title"], b["desc"]))
            own = ["{} +{}%".format(BONUS_TITLES.get(k, k), int(v * 100))
                   for k, v in b.get("bonus", {}).items()]
            lines.append(headed("   Бонус:", own, indent="     "))
        else:
            progress = _progress_text(b, stats, len(estates))
            lines.append("🔒 {} — {}".format(b["title"], progress))

    kb = Keyboard().row().add(Text("Назад"))
    await message.answer("\n".join(lines), keyboard=kb.get_json())
    await db.set_menu(vk_id, "banners")


def _gather_stats(player, estates_count, army, rating):
    """Собирает статистику игрока для проверки условий знамён."""
    return {
        "wins": player.get("wins", 0) or 0,
        "expeditions": player.get("expeditions_done", 0) or 0,
        "estates": estates_count,
        "market_trades": player.get("market_trades", 0) or 0,
        "garrison_total": sum(army.values()),
        "rating": rating,
    }


def _progress_text(banner, stats, estates_count):
    """Текст прогресса для неполученного знамени."""
    stat = banner.get("stat")
    need = banner.get("need", 1)
    if not stat:
        return "условие неизвестно"
    if stat == "estates":
        current = estates_count
    else:
        current = stats.get(stat, 0)
    return "{}/{}".format(min(current, need), need)
