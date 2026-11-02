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

    from game.achievements import gather_stats
    estates = await db.get_estates(vk_id)
    levels = await db.get_levels(vk_id)
    army = await db.get_army(vk_id)
    learned = await db.get_sciences(vk_id)
    stats = await gather_stats(player, levels, army, learned, estates)

    for b in BANNERS:
        if b["code"] in earned_codes:
            lines.append("✅ {} — {}".format(b["title"], b["desc"]))
            own = ["{} +{}%".format(BONUS_TITLES.get(k, k), int(v * 100))
                   for k, v in b.get("bonus", {}).items()]
            lines.append(headed("   Бонус:", own, indent="     "))
        else:
            progress = _progress_text(b, stats, len(estates))
            lines.append("🔒 {} — {}".format(b["title"], progress))

    kb = Keyboard().row().add(Text("🏠 Главная")).add(Text("Назад"))
    await message.answer("\n".join(lines), keyboard=kb.get_json())
    await db.set_menu(vk_id, "banners")


def _progress_text(banner, stats, estates_count):
    """Прогресс неполученного знамени: «38/50 побед над соседями».

    Голого «38/50» мало: игрок видит счёт, но не знает, чего ждать. Мера берётся
    из самого знамени (`unit`).
    """
    stat = banner.get("stat")
    desc = banner.get("desc", "")
    if not stat:
        return desc
    need = banner.get("need", 1)
    current = estates_count if stat == "estates" else stats.get(stat, 0)
    unit = banner.get("unit") or desc
    return "{}/{} {}".format(min(current, need), need, unit).strip()
