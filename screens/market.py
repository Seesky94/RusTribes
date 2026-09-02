"""Экран «Рынок».

Вынесено из main.py: список лотов и справка по командам торговли.
"""
import db

from screens.common import RES_TITLES, kb_main


async def send_market_menu(message, player):
    orders = await db.get_market_orders()
    lines = [
        "🛒 Рынок — торжище руси",
        "══════════════════════",
        "📌 Выставить: «рынок выставить <ресурс> <кол-во> <цена>»",
        "   ▶ пример: рынок выставить дерево 100 3",
        "🛍 Купить: «рынок купить <номер> <кол-во>»",
        "   ▶ пример: рынок купить 1 10",
        "❌ Снять свой лот: «рынок снять <номер>» (вернётся остаток)",
        "💡 Лот висит до 48 часов, потом снимается сам. Цена в золоте за 1 ед.",
        "══════════════════════",
        "Лоты в продаже:",
    ]
    if not orders:
        lines.append("  Пока пусто — выставь первый лот!")
    for row in orders[:20]:
        own = " (твой, снять: рынок снять {})".format(row["id"]) if int(row.get("seller_vk_id", -1)) == int(player["vk_id"]) else ""
        lines.append("  #{} {}: {} шт. — {} зол./шт.{}".format(
            row["id"], RES_TITLES.get(row["resource"], row["resource"]),
            row["remaining"], row["price"], own))
    await message.answer("\n".join(lines), keyboard=kb_main())
    await db.set_menu(player["vk_id"], "market")
