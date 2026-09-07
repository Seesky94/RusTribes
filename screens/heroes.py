# -*- coding: utf-8 -*-
"""Экран «Дружина»: именные витязи, их подвиги и выкуп павших."""
import time

import db
from screens.common import kb_menu, fmt_duration

from game.heroes import HEROES, HERO_BY_CODE, RANSOM_FAST, RANSOM_SLOW


async def send_heroes_screen(message, player):
    vk_id = player["vk_id"]
    rows = await db.get_heroes(vk_id)
    have = {h["code"]: h for h in rows}
    win_battles = await db.get_win_battles(vk_id)
    total_wins = int(dict(player).get("wins", 0) or 0)
    now = int(time.time())

    lines = ["⚔ Дружина — именные витязи", ""]
    earned = 0
    for h in HEROES:
        row = have.get(h["code"])
        if row:
            earned += 1
            title = h["title"]
            status = ""
            if row["dead"]:
                status = "💀 пал"
            elif row.get("wounded_until") and row["wounded_until"] > now:
                status = "🤕 ранен, вернётся через {}".format(
                    fmt_duration(row["wounded_until"] - now))
            elif row["state"] != "home":
                status = "🚩 в походе"
            else:
                status = "⚔ с ратью"
            lines.append("✅ {} — {}".format(title, status))
            lines.append("   {}".format(h["deed_desc"]))
        else:
            # Прогресс подвига.
            if h["code"] == "mikula":
                prog = min(h["deed"], total_wins)
            else:
                prog = min(h["deed"], win_battles.get(h["slot"], 0))
            lines.append("🔒 {} — {}/{} · {}".format(
                h["title"], prog, h["deed"], h["deed_desc"]))
    lines.append("")
    lines.append("Витязи открываются победами в боях с игроками и в обороне.")
    lines.append("Павшего можно выкупить: «витязь выкупить {}» — {} серебра сразу или {} и 24 часа.".format(
        "код", RANSOM_FAST, RANSOM_SLOW))
    lines.append("Получено: {}/{}".format(earned, len(HEROES)))
    await message.answer("\n".join(lines), keyboard=kb_menu())


async def send_hero_detail(message, player, code):
    vk_id = player["vk_id"]
    row = await db.get_hero(vk_id, code)
    cfg = HERO_BY_CODE.get(code)
    if not cfg:
        await message.answer("Нет такого витязя.")
        return
    now = int(time.time())
    if not row:
        await message.answer("🔒 Витязь «{}» ещё не открыт. Подвиг: {}.".format(
            cfg["title"], cfg["deed_desc"]))
        return
    lines = ["⚔ {}".format(cfg["title"]), cfg["deed_desc"]]
    from game.units import UNIT_BY_CODE
    unit = UNIT_BY_CODE.get(cfg["slot"])
    lines.append("Род: {}".format(unit.title if unit else cfg["slot"]))
    bonus_txt = []
    b = cfg.get("bonus", {})
    if b.get("attack"):
        bonus_txt.append("+{}% к силе рода".format(round(b["attack"] * 100)))
    if b.get("defense"):
        bonus_txt.append("+{}% к обороне рода".format(round(b["defense"] * 100)))
    if b.get("heal"):
        bonus_txt.append("лечение +{}%".format(round(b["heal"] * 100)))
    if b.get("carry"):
        bonus_txt.append("обоз +{}%".format(round(b["carry"] * 100)))
    if b.get("caster_cap"):
        bonus_txt.append("жрецы до {}%".format(round(b["caster_cap"] * 100)))
    if bonus_txt:
        lines.append("Баф: {}".format(", ".join(bonus_txt)))
    if row["dead"]:
        lines.append("💀 Витязь пал в бою.")
        lines.append("«витязь выкупить {}» — {} серебра сразу, или {} и 24 часа.".format(code, RANSOM_FAST, RANSOM_SLOW))
    elif row.get("wounded_until") and row["wounded_until"] > now:
        lines.append("🤕 Ранен — вернётся в строй через {}.".format(fmt_duration(row["wounded_until"] - now)))
    elif row["state"] != "home":
        lines.append("🚩 Сейчас в походе.")
    else:
        lines.append("⚔ Готов идти в бой.")
    await message.answer("\n".join(lines), keyboard=kb_menu())


async def handle_hero_ransom(message, player, code):
    vk_id = player["vk_id"]
    row = await db.get_hero(vk_id, code)
    cfg = HERO_BY_CODE.get(code)
    if not row or not cfg:
        await message.answer("Нет такого витязя.")
        return
    if not row["dead"]:
        await message.answer("«{}» не пал — выкупать нечего.".format(cfg["title"]))
        return
    silver = dict(player).get("silver", 0) or 0
    if silver < RANSOM_FAST:
        await message.answer("Не хватает серебра: мгновенный выкуп — {} (у тебя {}), долгий — {} и 24 часа.".format(
            RANSOM_FAST, silver, RANSOM_SLOW))
        return
    if await db.ransom_hero(vk_id, code, RANSOM_FAST):
        await message.answer("💫 Витязь «{}» возвращён в строй за {} серебра.".format(cfg["title"], RANSOM_FAST))
    else:
        await message.answer("Не удалось выкупить: не хватает серебра.")