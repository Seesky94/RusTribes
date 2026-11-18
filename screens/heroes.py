# -*- coding: utf-8 -*-
"""Экран «Дружина»: именные витязи, их подвиги и выкуп павших."""
import time

import db
from game.textfmt import headed, silver as silver_text
from screens.common import kb_heroes, kb_hero_ransom, kb_hero_ransom_confirm, fmt_duration
from game.heroes import (HEROES, HERO_BY_CODE, MECHANIC_RULES, resolve_hero_code, deed_progress,
                         ransom_fast, ransom_slow)


async def _ransoms(player) -> tuple:
    """Цены выкупа с наукой игрока: «Витяжий устав» делает выкуп дешевле."""
    learned = await db.get_sciences(player["vk_id"])
    return ransom_fast(learned), ransom_slow(learned)


def _unknown_hero_text(text) -> str:
    """Имя не узнали: называем принятые имена, а не общее «нет такого».

    В «Дружине» витязи стоят по именам, и игрок несёт имя в команду дословно.
    Ответ «Нет такого витязя» на верное имя читается как отказ от выкупа, а
    не как опечатка. Заодно рядом — все имена в одном месте.
    """
    names = ", ".join(h["title"] for h in HEROES)
    return "Не знаю витязя «{}».\nИмена: {}.".format((text or "").strip() or "—", names)


async def _locked_hero_text(player, cfg) -> str:
    """Карточка ещё не открытого витязя: подвиг и прогресс.

    Тем же счётом, что список «Дружины» и карточка (`deed_progress`).
    """
    vk_id = player["vk_id"]
    win_battles = await db.get_win_battles(vk_id)
    deeds = await db.get_hero_deeds(vk_id)
    total_wins = int(dict(player).get("wins", 0) or 0)
    prog = deed_progress(cfg, total_wins, win_battles, deeds)
    bar = "▰" * prog + "▱" * (cfg["deed"] - prog) if cfg["deed"] <= 30 else ""
    text = "🔒 Витязь «{}» ещё не открыт.\nПодвиг: {}.".format(cfg["title"], cfg["deed_desc"])
    if bar:
        text += "\nПрогресс: {} {}/{}".format(bar, prog, cfg["deed"])
    else:
        text += "\nПрогресс: {}/{}".format(prog, cfg["deed"])
    return text


async def send_heroes_screen(message, player):
    vk_id = player["vk_id"]
    rows = await db.get_heroes(vk_id)
    have = {h["code"]: h for h in rows}
    win_battles = await db.get_win_battles(vk_id)
    deeds = await db.get_hero_deeds(vk_id)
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
            # Прогресс подвига — по метрике самого витязя.
            prog = deed_progress(h, total_wins, win_battles, deeds)
            lines.append("🔒 {} — {}/{} · {}".format(
                h["title"], prog, h["deed"], h["deed_desc"]))
    lines.append("")
    lines.append("Витязи открываются победами в боях с игроками и в обороне.")
    _fast, _slow = await _ransoms(player)
    lines.append("Команды: «витязь <имя>» — подробности, «витязь выкупить <имя>» — {} сразу или {} и 24 часа.".format(
        silver_text(_fast), silver_text(_slow)))
    lines.append("Получено: {}/{}".format(earned, len(HEROES)))
    await message.answer("\n".join(lines), keyboard=kb_heroes())
    await db.set_menu(player["vk_id"], "heroes")


async def send_hero_detail(message, player, code):
    vk_id = player["vk_id"]
    code = resolve_hero_code(code)
    if not code:
        await message.answer(_unknown_hero_text(code), keyboard=kb_heroes())
        await db.set_menu(vk_id, "heroes")
        return
    row = await db.get_hero(vk_id, code)
    cfg = HERO_BY_CODE.get(code)
    now = int(time.time())
    if not row:
        # Ещё не открытый витязь: имя верное, а выкупать нечего.
        await message.answer(await _locked_hero_text(player, cfg), keyboard=kb_heroes())
        await db.set_menu(vk_id, "heroes")
        return
    lines = ["⚔ {}".format(cfg["title"]), cfg["deed_desc"]]
    from game.units import UNIT_BY_CODE
    unit = UNIT_BY_CODE.get(cfg["slot"])
    lines.append("Род: {}".format(unit.title if unit else cfg["slot"]))
    # Название фирменной механики — чтобы отчёт о бое («🎯 Наши витязи:
    # «Таран»») не ссылался на термин, которого нет у витязя в карточке.
    # Без разбора правил: что она делает, игрок видит в бою.
    mech = MECHANIC_RULES.get(cfg.get("mechanic") or "")
    if mech:
        lines.append("Умение: {}".format(mech[0]))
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
    if b.get("caster"):
        bonus_txt.append("жрецы сильнее на {}%".format(round(b["caster"] * 100)))
    if bonus_txt:
        # Усиления витязя — столбиком: одной строкой перечень уезжает вправо.
        lines.append(headed("Баф:", bonus_txt))
    if cfg["slot"] in ("healer", "caster", "carrier"):
        # Тыл не дерётся и в схватке не гибнет, но при отходе рати его топят и
        # рубат (это считает battle.support_losses). В карточке витязя про это
        # не было сказано нигде, а риск стоит рядом с самим обозом.
        lines.append("Тыл: жрецы, лекари и обоз теряются, когда рать дрогнула.")
    if row["dead"]:
        _fast, _slow = await _ransoms(player)
        lines.append("💀 Витязь пал в бою.")
        lines.append("«витязь выкупить {}» — {} сразу, или {} и 24 часа.".format(
            cfg["title"], silver_text(_fast), silver_text(_slow)))
    elif row.get("wounded_until") and row["wounded_until"] > now:
        lines.append("🤕 Ранен — вернётся в строй через {}.".format(fmt_duration(row["wounded_until"] - now)))
    elif row["state"] != "home":
        lines.append("🚩 Сейчас в походе.")
    else:
        lines.append("⚔ Готов идти в бой.")
    if row["dead"]:
        await message.answer("\n".join(lines), keyboard=kb_hero_ransom())
        await db.set_menu(player["vk_id"], "hero:ransom:{}".format(code))
    else:
        await message.answer("\n".join(lines), keyboard=kb_heroes())
        await db.set_menu(player["vk_id"], "heroes")


async def send_hero_ransom_confirm(message, player):
    """Первый шаг выкупа по кнопке: подтверждение перед списанием серебра."""
    vk_id = player["vk_id"]
    menu = player.get("menu") or ""
    if not menu.startswith("hero:ransom:") or menu.startswith("hero:ransom:confirm"):
        await message.answer("Выкуп открывают из карточки павшего витязя в «Дружине».",
                             keyboard=kb_heroes())
        await db.set_menu(vk_id, "heroes")
        return
    code = menu.split(":", 2)[2]
    cfg = HERO_BY_CODE.get(code)
    if not cfg:
        await message.answer("Нет такого витязя.")
        return
    silver = dict(player).get("silver", 0) or 0
    _fast, _slow = await _ransoms(player)
    if silver < _fast:
        await message.answer("Не хватает серебра: мгновенный выкуп — {} (у тебя {}), долгий — {} и 24 часа.".format(
            silver_text(_fast), silver_text(silver), silver_text(_slow)), keyboard=kb_heroes())
        await db.set_menu(vk_id, "heroes")
        return
    await message.answer(
        "💫 Выкупить «{}» за {}? Витязь сразу вернётся в строй.".format(
            cfg["title"], silver_text(_fast)),
        keyboard=kb_hero_ransom_confirm())
    await db.set_menu(vk_id, "hero:ransom:confirm:{}".format(code))


async def do_hero_ransom_confirm(message, player):
    """Второй шаг: игрок подтвердил выкуп по кнопке — списываем серебро."""
    menu = player.get("menu") or ""
    if not menu.startswith("hero:ransom:confirm:"):
        await message.answer("Выкуп уже обработан или отменён.")
        return
    code = menu.split(":", 3)[3]
    await handle_hero_ransom(message, player, code)


async def handle_hero_ransom(message, player, code):
    vk_id = player["vk_id"]
    text = code
    code = resolve_hero_code(code)
    if not code:
        await message.answer(_unknown_hero_text(text), keyboard=kb_heroes())
        await db.set_menu(vk_id, "heroes")
        return
    row = await db.get_hero(vk_id, code)
    cfg = HERO_BY_CODE.get(code)
    if not row or not cfg:
        # Имя верное, а витязя в дружине нет: говорим, сколько осталось до
        # открытия, — иначе игрок трижды повторяет ту же команду впустую.
        await message.answer(
            await _locked_hero_text(player, cfg)
            + "\nВыкупают только павших витязей своей дружины.",
            keyboard=kb_heroes())
        await db.set_menu(vk_id, "heroes")
        return
    if not row["dead"]:
        await message.answer("«{}» не пал.".format(cfg["title"]))
        return
    silver = dict(player).get("silver", 0) or 0
    _fast, _slow = await _ransoms(player)
    if silver < _fast:
        await message.answer("Не хватает серебра: мгновенный выкуп — {} (у тебя {}), долгий — {} и 24 часа.".format(
            silver_text(_fast), silver_text(silver), silver_text(_slow)))
        return
    result = await db.ransom_hero(vk_id, code, _fast)
    if result == "ok":
        await message.answer("💫 Витязь «{}» возвращён в строй за {}.".format(
            cfg["title"], silver_text(_fast)), keyboard=kb_heroes())
    elif result == "poor":
        await message.answer("Не хватает серебра: мгновенный выкуп — {} (у тебя {}), долгий — {} и 24 часа.".format(
            silver_text(_fast), silver_text(silver), silver_text(_slow)))
    elif result == "alive":
        await message.answer("«{}» не пал.".format(cfg["title"]))
    else:
        await message.answer("Нет такого витязя.")
    await db.set_menu(vk_id, "heroes")
