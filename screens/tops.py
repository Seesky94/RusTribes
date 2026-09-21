"""Экран «🏆 Списки»: города, воеводы, братчины и подвиги мира.

Раньше кнопка «🏆 Списки» сразу вываливала рейтинг городов. Теперь это подраздел
с четырьмя списками: города и братчины считаются раз в сутки (снапшот в БД),
воеводы и подвиги читаются живыми — они дёшевы и от снапшота только врали бы.
"""
import time

import db
from game.achievements import ACHIEVEMENTS
from game.ranks import compute_rating

from screens.common import _as_dict, kb_tops

TOP_REFRESH_SEC = 86400  # списки городов и братчин обновляются раз в сутки
CLAN_LIMIT = 10
WARLORD_LIMIT = 12
DEED_LIMIT = 15


def _stamp(ts: int) -> str:
    return time.strftime("%d.%m %H:%M", time.localtime(int(ts)))


def _short_date(stamp: str) -> str:
    """«2026-08-27 14:37:59» → «27.08»."""
    text = str(stamp or "")
    if len(text) >= 10 and text[4] == "-" and text[7] == "-":
        return "{}.{}".format(text[8:10], text[5:7])
    return text[:5]


async def _build_rows() -> tuple:
    """Считает оба списка одним проходом: слава городов и сила братчин.

    Слава братчины — сумма славы её участников: и сила, и многолюдство видны
    сразу, а отдельного «клан-рейтинга» в игре нет.
    """
    clans = {c["id"]: c for c in await db.all_clans()}
    clan_of = {}
    for cid in clans:
        for vk_id in await db.clan_member_ids(cid):
            clan_of[int(vk_id)] = cid

    cities = []
    clan_totals = {}
    for vk_id in await db.get_players_ids():
        player = await db.get_player(vk_id)
        if not player:
            continue
        levels = await db.get_levels(vk_id)
        learned = await db.get_sciences(vk_id)
        estates = await db.get_estates(vk_id)
        player = _as_dict(player)
        rating = compute_rating(player, levels, learned, estates)
        cities.append((rating, player.get("city_name") or "Новое городище",
                       player.get("name") or "Игрок"))
        cid = clan_of.get(int(vk_id))
        if cid is not None:
            clan_totals[cid] = clan_totals.get(cid, 0) + rating

    cities.sort(reverse=True)
    clan_rows = [(total, clans[cid]["name"], clans[cid]["members"])
                 for cid, total in clan_totals.items()]
    clan_rows.sort(reverse=True)
    return cities, clan_rows


async def _snapshots() -> dict:
    """Снапшот списков (города и братчины): пересчитывается, если старше суток."""
    now = int(time.time())
    snap = await db.get_tops_snapshot()
    if snap and now - snap["updated_at"] < TOP_REFRESH_SEC and snap["players"]:
        return snap
    city_rows, clan_rows = await _build_rows()
    await db.set_tops_snapshot(now, city_rows, clan_rows)
    return {"updated_at": now, "players": city_rows, "clans": clan_rows}


async def send_tops_menu(message, player):
    """Подраздел «Списки»: четыре списка и что за ними стоит."""
    lines = [
        "🏆 Списки",
        "══════════════════════",
        "🏰 Города — слава городов и их князей",
        "⚔ Воеводы — победы над соседями",
        "🤝 Братчины — сила братств",
        "🏅 Подвиги — кто добился первым",
    ]
    await message.answer("\n".join(lines), keyboard=kb_tops())
    await db.set_menu(player["vk_id"], "tops")


async def top_cities_text(limit: int = 10) -> str:
    """Ратные списки городов: снапшот раз в 24 часа (не пересчёт на каждом тапе)."""
    snap = await _snapshots()
    rows = snap["players"]
    updated_at = snap["updated_at"]
    lines = ["🏆 Ратные списки", "Лучшие города мира:",
             "🔄 Обновляются раз в сутки · последнее обновление {}".format(_stamp(updated_at))]
    if not rows:
        lines.append("Пока на сервере нет игроков.")
    for i, (rating, city, name) in enumerate(rows[:limit], 1):
        lines.append("{}. 🏰 {} — {}\n   ⭐ {}".format(i, city, name, rating))
    return "\n".join(lines)


async def send_top_cities(message, player):
    await message.answer(await top_cities_text(), keyboard=kb_tops())
    await db.set_menu(player["vk_id"], "tops:cities")


async def send_top_warlords(message, player):
    """Воеводы: у кого больше побед над соседями (живой запрос, без снапшота)."""
    rows = await db.top_warlords(WARLORD_LIMIT)
    lines = ["🏆 Воеводы", "Больше всех побеждал соседей:"]
    if not rows:
        lines.append("Пока никто не ходил на соседа.")
    for i, row in enumerate(rows, 1):
        lines.append("{}. ⚔ {} — {}\n   побед: {}".format(
            i, row.get("name") or "Игрок", row.get("city_name") or "Новое городище",
            int(row.get("wins") or 0)))
    await message.answer("\n".join(lines), keyboard=kb_tops())
    await db.set_menu(player["vk_id"], "tops:warlords")


async def send_top_clans(message, player):
    """Братчины: слава участников и их число."""
    snap = await _snapshots()
    rows = snap["clans"]
    updated_at = snap["updated_at"]
    lines = ["🏆 Ратные списки братчин", "Сильнейшие братства мира:",
             "🔄 Обновляются раз в сутки · последнее обновление {}".format(_stamp(updated_at))]
    if not rows:
        lines.append("Пока на сервере нет братчин.")
    for i, (rating, name, members) in enumerate(rows[:CLAN_LIMIT], 1):
        lines.append("{}. 🤝 {}\n   слава: {} · участников: {}".format(
            i, name, rating, members))
    await message.answer("\n".join(lines), keyboard=kb_tops())
    await db.set_menu(player["vk_id"], "tops:clans")


async def send_top_deeds(message, player):
    """Подвиги: по каждому достижению — кто взял его первым."""
    rows = await db.first_deeds()
    by_code = {a["code"]: a for a in ACHIEVEMENTS}
    # Незнакомый код (достижение снято, а запись осталась) в счёт не идёт,
    # иначе в нумерации появлялась бы дыра.
    known = [(by_code[row["code"]], row) for row in rows if row.get("code") in by_code]
    lines = ["🏆 Подвиги мира", "Кто добился первым ({} из {}):".format(
        len(known), len(ACHIEVEMENTS))]
    if not known:
        lines.append("Пока ни одного подвига.")
    for i, (deed, row) in enumerate(known[:DEED_LIMIT], 1):
        lines.append("{}. {} — {} ({})".format(
            i, deed["title"], row.get("name") or "Игрок", _short_date(row.get("earned_at"))))
    if len(known) > DEED_LIMIT:
        lines.append("…и ещё {}.".format(len(known) - DEED_LIMIT))
    await message.answer("\n".join(lines), keyboard=kb_tops())
    await db.set_menu(player["vk_id"], "tops:deeds")


__all__ = [
    "send_tops_menu", "send_top_cities", "send_top_warlords",
    "send_top_clans", "send_top_deeds", "top_cities_text",
    "TOP_REFRESH_SEC",
]
