"""Братчина: меню, казна, участники, дипломатия, приглашения и роли."""

import re
import time

from vkbottle import Keyboard, Text

import db
from runtime import log
from game.messaging import notify, notify_clan_members
from game.clan_rights import (POSTS, can_appoint, can_manage_order, deny_text,
                              may, parse_post, post_lines, post_of, role_of)
from game.worldmap import KEEP_MARK
from screens.commands import norm
from screens.common import RES_TITLES, RES_ORDER, EMOJI
from screens.rally import handle_rally

ROLE_TITLES = {"leader": "глава", "officer": "старшина", "member": "дружинник"}

# Права живут в одном месте — game/clan_rights.py: уровень (глава, старшина,
# дружинник) про порядок, чин (воевода, казначей, разведчик, дипломат) про дело.
_clan_role = role_of


def kb_clan_main(role, keep=None):
    """Главный экран братчины: разделы, а не действия.

    Кнопки порядка (приглашения, заявки, роли, выход) уехали в «🛡 Управление»
    (21.09), чтобы главный экран был одинаковым для всех и не пух от прав
    главы. Кнопки роспуска братчины нет вовсе: это команда, а не то, что жмут
    между делом.

    Крепость (21.09) — общий город братчины: подпись кнопки меняется вместе
    со ступенью («На Заставу», «В Острог»…), а у главы без крепости на этом
    месте стоит основание.
    """
    from screens.keep import found_button, keep_button

    kb = Keyboard()
    kb.row().add(Text("💰 Казна")).add(Text("👥 Участники"))
    kb.row().add(Text("⚔ Ратный сбор")).add(Text("🤝 Дипломатия"))
    if keep:
        kb.row().add(Text(keep_button(keep["level"]))).add(Text("📜 История"))
    elif role == "leader":
        kb.row().add(Text(found_button())).add(Text("📜 История"))
    else:
        kb.row().add(Text("📜 История"))
    kb.row().add(Text("🛡 Управление"))
    kb.row().add(Text("🏠 Главная")).add(Text("Назад"))
    return kb


def kb_clan_manage(clan):
    """«🛡 Управление»: порядок — главе и старшинам, чины видит вся братчина."""
    kb = Keyboard()
    if can_manage_order(clan):
        kb.row().add(Text("✉️ Пригласить")).add(Text("📥 Заявки"))
        kb.row().add(Text("🛡 Назначить")).add(Text("🚫 Исключить"))
    kb.row().add(Text("🧭 Чины")).add(Text("👥 Участники"))
    if can_appoint(clan):
        kb.row().add(Text("✏️ Переименовать братчину"))
    if role_of(clan) != "leader":
        # Глава выйти не может: братчину он передаёт или распускает командой.
        kb.row().add(Text("🚪 Выйти"))
    kb.row().add(Text("🏠 Главная")).add(Text("Назад"))
    return kb


async def send_clan_manage(message, player, clan):
    """Раздел «🛡 Управление»: порядок в братчине и выход из неё."""
    await message.answer("🛡 Управление братчиной «{}»".format(clan["name"]),
                         keyboard=kb_clan_manage(clan).get_json())
    await db.set_menu(player["vk_id"], "clan:manage")


async def send_clan_posts(message, player, clan):
    """«🧭 Чины»: кто что ведёт и кто может это взять на себя.

    Чина держит один человек, а пустой чин — дело главы и старшин: так малая
    братчина работает как раньше, а большая раздаёт дела по людям. Чины
    раздаёт глава, и снять чин кнопкой может тоже только он.
    """
    holders = await db.clan_posts(clan["id"])
    lines = ["🧭 Чины братчины «{}»".format(clan["name"])]
    lines.extend(post_lines(holders))
    mine = POSTS.get(post_of(clan))
    lines.append("Твой чин: {}".format(mine or "нет"))
    kb = Keyboard(inline=True)
    if can_appoint(clan):
        lines.append("\nРаздаёт чины глава: «братчина чин <ID> воевода»,"
                     " снять — «братчина чин <ID> снять».")
    else:
        lines.append("Чины раздаёт глава.")
    kb.row().add(Text("🏠 Главная")).add(Text("Назад"))
    await message.answer("\n".join(lines), keyboard=kb.get_json())
    await db.set_menu(player["vk_id"], "clan:posts")


async def handle_clan_post(message, player, clan, sub):
    """«братчина чин <ID> <чин|снять>» — раздача чинов главой."""
    if not can_appoint(clan):
        await message.answer("Чины раздаёт глава братчины.")
        return
    args = sub.split()
    if len(args) < 3 or not args[1].isdigit():
        await send_clan_posts(message, player, clan)
        return
    target = int(args[1])
    word = " ".join(args[2:]).lower()
    members = await db.clan_members_info(clan["id"])
    who = next((m for m in members if int(m["vk_id"]) == target), None)
    if not who:
        await message.answer("Этот игрок не в твоей братчине.")
        return
    clearing = word.startswith(("снять", "освобод"))
    code = "" if clearing else parse_post(word)
    if not clearing and not code:
        await message.answer("Чины: {}. Например: «братчина чин {} воевода».".format(
            ", ".join(POSTS.values()), target))
        return
    if not await db.assign_clan_post(clan["id"], target, code):
        await message.answer("Не вышло назначить.")
        return
    if code:
        await notify(target, "🧭 Твой чин в братчине: {}.".format(POSTS[code]))
        await notify_clan_members(clan["id"], "🧭 {} — {}. Дело: {}.".format(
            who["name"], POSTS[code], _duty_text(code)))
    else:
        await notify(target, "🧭 Ты больше не держишь чин в братчине.")
        await notify_clan_members(clan["id"], "🧭 Чин освобождён — {}.".format(who["name"]))
    await send_clan_posts(message, player, await db.get_member_clan(player["vk_id"]))


def _duty_text(code: str) -> str:
    """Что ведёт чин: по этому же названию строится и строка отказа."""
    from game.clan_rights import DUTIES
    duty = next(d for d, (post, _) in DUTIES.items() if post == code)
    return DUTIES[duty][1]


async def send_clan_menu(message, player, clan=None):
    clan = clan or await db.get_member_clan(player["vk_id"])
    if not clan:
        kb = Keyboard(inline=True)
        kb.row().add(Text("✍️ Создать братчину"))
        orphaned = await db.count_orphan_memberships(player["vk_id"])
        txt = "🤝 Ты пока не в братчине."
        if orphaned:
            txt += "\n\n⚠ Найдены повреждённые записи о твоих членствах ({}).".format(orphaned)
            kb.row().add(Text("🧹 Починить членства"))
        await message.answer(txt, keyboard=kb.get_json())
        await db.set_menu(player["vk_id"], "clan:main")
        return
    role = _clan_role(clan)
    keep = await db.get_keep(clan["id"])
    members = await db.clan_members_info(clan["id"])
    leader = next((m for m in members if m["role"] == "leader"), None)
    # Список участников живёт на своём экране: на главном только сводка, иначе
    # на большой братчине сообщение превращалось в простыню.
    lines = [
        "🤝 Братчина «{}»".format(clan["name"]),
        "👑 Глава: {}".format(leader["name"] if leader else "—"),
        "🛡 Участников: {}".format(len(members)),
        "   твоя роль: {}".format(ROLE_TITLES.get(role, "дружинник")),
    ]
    if post_of(clan):
        lines.append("   твой чин: {}".format(POSTS[post_of(clan)]))
    treas = [(r, int(clan[r] or 0)) for r in RES_ORDER if int(clan[r] or 0) > 0]
    if treas:
        lines.append("💰 В казне: {}".format(", ".join(
            "{} {}".format(EMOJI.get(r, "•"), v) for r, v in treas[:4])))
    else:
        lines.append("💰 Казна пуста.")
    if keep:
        from game.keep import level_of
        lines.append("{} Крепость «{}» — {} в ({}, {})".format(
            KEEP_MARK, keep["name"], level_of(keep["level"]).name,
            keep["x"], keep["y"]))
    kb = kb_clan_main(role, keep)
    await message.answer("\n".join(lines), keyboard=kb.get_json())
    await db.set_menu(player["vk_id"], "clan:main")


async def send_clan_treasury(message, player, clan):
    """Казна: остаток и кнопки — без пояснений, что каждая из них делает.

    Раньше здесь были и кнопка «Казна» (на экране казны!), и четыре длинные
    кнопки-команды, и строки вроде «Взнос — на экран взносов» и «Выдать —
    кнопками ниже»: подписи кнопок говорят это сами.
    """
    from game.keep import clan_store_cap

    cap = clan_store_cap(await db.get_keep_built(int(clan["id"])))
    lines = ["💰 Казна братчины «{}»".format(clan["name"]),
             "📦 Вместимость кладовой: {} каждого".format(cap)]
    treas = {r: int(clan[r] or 0) for r in RES_ORDER}
    if not any(treas.values()):
        lines.append("Казна пуста.")
    else:
        for r in RES_ORDER:
            if treas[r]:
                lines.append("  {} {}: {}".format(EMOJI.get(r, "•"), RES_TITLES[r], treas[r]))
    kb = Keyboard(inline=True)
    kb.row().add(Text("📦 Взнос")).add(Text("📜 История"))
    if may(clan, "treasury"):
        kb.row().add(Text("📤 Выдать")).add(Text("📜 Свиток для всех"))
    kb.row().add(Text("🏠 Главная")).add(Text("Назад"))
    await message.answer("\n".join(lines), keyboard=kb.get_json())
    await db.set_menu(player["vk_id"], "clan:treasury")


# Взнос: короткие подписи-суммы вместо длинных кнопок-команд. Серебро — тоже
# ресурс казны (на него братчина покупает свитки для всех).
DONATE_PRESETS = (
    ("wood", 100), ("grain", 100), ("stone", 100),
    ("gold", 50), ("iron", 50), ("silver", 10),
)


async def send_clan_donate_menu(message, player, clan):
    """Экран «📦 Взнос»: суммы кнопками, любую другую — командой."""
    lines = [
        "📦 Взнос в казну братчины «{}»".format(clan["name"]),
        "Любое число — «братчина взнос дерево 100».",
    ]
    kb = Keyboard(inline=True)
    for i, (res, amount) in enumerate(DONATE_PRESETS):
        if i % 3 == 0:
            kb.row()
        kb.add(Text("📦 {} {}".format(RES_TITLES[res], amount)))
    kb.row().add(Text("💰 Казна")).add(Text("🏠 Главная")).add(Text("Назад"))
    await message.answer("\n".join(lines), keyboard=kb.get_json())
    await db.set_menu(player["vk_id"], "clan:donate")


# Сколько дней десятины показывать в журнале: дальше игрок всё равно не смотрит,
# а список по дням не должен расти бесконечно.
TITHE_DAYS = 7


def _day_label(day: str) -> str:
    """День сводки: «сегодня», «вчера» или «21.09»."""
    today = time.strftime("%Y-%m-%d")
    yesterday = time.strftime("%Y-%m-%d", time.localtime(time.time() - 86400))
    if day == today:
        return "сегодня"
    if day == yesterday:
        return "вчера"
    if len(day) == 10 and day[4] == "-":
        return "{}.{}".format(day[8:10], day[5:7])
    return day or "—"


def tithe_lines(rows) -> list:
    """Десятина по дням: строка на день и игрока — сколько принёс за сутки.

    Каждый род каждого грабежа даёт свою запись в журнале — построчно это был
    сплошной поток («принёс десятину: +9 Золото», и так сотни строк), в котором
    тонуло всё остальное. Здесь они сложены в те же сутки.
    """
    days = {}
    for r in rows:
        key = (r.get("day") or "", int(r.get("vk_id") or 0))
        item = days.setdefault(key, {
            "name": r.get("actor_name") or ("Кто-то" if r.get("vk_id") else "Добыча"),
            "res": {},
        })
        resource = r.get("resource")
        item["res"][resource] = item["res"].get(resource, 0) + int(r.get("total") or 0)
    if not days:
        return []
    ordered = sorted(days.items(),
                     key=lambda kv: (kv[0][0], sum(kv[1]["res"].values())), reverse=True)
    lines = ["💰 Десятина с добычи — по дням:"]
    for (day, _vk), item in ordered:
        amounts = ", ".join("{} +{}".format(RES_TITLES.get(res, res), item["res"][res])
                            for res in RES_ORDER if item["res"].get(res))
        lines.append("   • {} · {}: {}".format(_day_label(day), item["name"], amounts))
    return lines


async def send_clan_treasury_log(message, player, clan):
    """Журнал казны: важное сразу, десятина — сводкой за сутки.

    Вклады и выдачи показываются сразу и поимённо, десятина — одной строкой на
    день и игрока: за месяц она даёт тысячи записей, и построчно её читать
    незачем (кто сколько принёс, видно в суточной строке).
    """
    rows = await db.get_treasury_ops(clan["id"])
    tithe = tithe_lines(await db.get_clan_tithe_days(clan["id"], TITHE_DAYS))
    lines = ["📜 Журнал казны — «{}»".format(clan["name"])]
    if not rows and not tithe:
        lines.append("Пока пусто: вклады, выдачи и свитки появятся здесь.")
    for r in rows:
        ago = int(time.time()) - int(r.get("ts") or 0)
        when = "только что" if ago < 60 else "{} мин назад".format(ago // 60)
        actor = r.get("actor_name") or ("Кто-то" if r.get("vk_id") else "—")
        amount = r.get("amount")
        res_name = RES_TITLES.get(r.get("resource"), (r.get("resource") or "").lower())
        if r["kind"] == "donate":
            lines.append("• 📦 {} внёс +{} {} — {}".format(actor, amount, res_name, when))
        elif r["kind"] == "payout":
            target = r.get("target_name") or "участнику"
            lines.append("• 📤 {} выдал {} {} (кому: {}) — {}".format(actor, amount, res_name, target, when))
        elif r["kind"] == "scroll":
            lines.append("• 📜 {} купил свиток «{}» за {} серебра — {}".format(actor, r.get("note") or "?", amount, when))
        elif r["kind"] == "gift":
            where = " ({})".format(r.get("note")) if r.get("note") else ""
            lines.append("• 🎁 {} принёс дар: +{} {}{} — {}".format(
                actor, amount, res_name, where, when))
        else:
            lines.append("• {}".format(r.get("note") or r["kind"]))
    if tithe:
        lines.append("")
        lines.extend(tithe)
    kb = Keyboard(inline=True)
    kb.row().add(Text("🏠 Главная")).add(Text("Назад"))
    await message.answer("\n".join(lines), keyboard=kb.get_json())
    await db.set_menu(player["vk_id"], "clan:treasury_log")


async def send_clan_members(message, player, clan):
    members = await db.clan_members_info(clan["id"])
    lines = ["👥 Участники братчины «{}»:".format(clan["name"])]
    for m in members:
        duty = " · {}".format(POSTS[m["post"]]) if m.get("post") else ""
        lines.append("• {} — {}{} ({})".format(
            m["name"], ROLE_TITLES.get(m["role"], "дружинник"), duty,
            m["city_name"] or "—"))
    kb = Keyboard(inline=True)
    kb.row().add(Text("🏠 Главная")).add(Text("Назад"))
    await message.answer("\n".join(lines), keyboard=kb.get_json())
    await db.set_menu(player["vk_id"], "clan:members")


async def send_clan_diplomacy(message, player, clan):
    role = _clan_role(clan)
    lines = ["🤝 Дипломатия — братчина «{}»".format(clan["name"])]
    rels = await db.diplomacy_list(clan["id"])
    if not rels:
        lines.append("Пока нет ни союзов, ни войн.")
    for r in rels:
        if r["kind"] == "war":
            lines.append("⚔ Война с «{}»".format(r["name"]))
        elif r["kind"] == "alliance":
            lines.append("🤝 Союз с «{}»".format(r["name"]))
        else:
            lines.append("✉️ «{}» предлагает союз".format(r["name"]))
    if may(clan, "diplomacy"):
        lines.append("\nКоманды:")
        lines.append("• «братчина союз <название>» — предложить союз")
        lines.append("• «братчина война <название>» — объявить войну")
        lines.append("• «братчина мир <название>» — заключить мир")
    else:
        lines.append("\nДипломатию ведёт глава или дипломат.")
    kb = Keyboard(inline=True)
    if may(clan, "diplomacy"):
        kb.row().add(Text("🤝 Предложить союз")).add(Text("⚔ Объявить войну")).add(Text("🕊 Мир"))
        for r in rels:
            if r["kind"] == "alliance_request" and int(r["requested_by"]) != int(clan["id"]):
                # Кнопки несут настоящую команду: раньше они слали «🤝 Принять союз X»,
                # а такой команды роутер не знал — кнопка молчала.
                kb.row().add(Text("братчина союз принять {}".format(r["name"])))
                kb.row().add(Text("братчина союз отклонить {}".format(r["name"])))
    kb.row().add(Text("🏠 Главная")).add(Text("Назад"))
    await message.answer("\n".join(lines), keyboard=kb.get_json())
    await db.set_menu(player["vk_id"], "clan:diplomacy")


async def handle_clan_alliance(message, player, clan, sub):
    if not may(clan, "diplomacy"):
        await message.answer(deny_text("diplomacy"))
        return
    args = sub.split()
    action = args[1] if len(args) > 1 else "предложить"
    if action in ("принять", "отклонить"):
        name = " ".join(args[2:]) if len(args) > 2 else ""
    else:
        action = "предложить"
        name = " ".join(args[1:])
    if not name:
        await message.answer("С кем союз?")
        return
    target = await db.get_clan_by_name_ci(name)
    if not target:
        await message.answer("Нет такой братчины.")
        return
    tid = int(target["id"])
    if tid == int(clan["id"]):
        await message.answer("С самими собой союз не заключают.")
        return
    existing = await db.get_diplomacy(clan["id"], tid)
    if action == "принять":
        if not existing or existing["kind"] != "alliance_request" or int(existing["requested_by"]) != tid:
            await message.answer("«{}» не предлагала тебе союз.".format(target["name"]))
            return
        await db.set_diplomacy(clan["id"], tid, "alliance")
        await notify_clan_members(clan["id"], "🤝 Союз с братчиной «{}» заключён!".format(target["name"]))
        await notify_clan_members(tid, "🤝 Братчина «{}» приняла твой союз!".format(clan["name"]))
        await send_clan_diplomacy(message, player, clan)
        return
    if action == "отклонить":
        if not existing or existing["kind"] != "alliance_request" or int(existing["requested_by"]) != tid:
            await message.answer("«{}» не предлагала тебе союз.".format(target["name"]))
            return
        await db.remove_diplomacy(clan["id"], tid)
        await notify_clan_members(tid, "🚫 Братчина «{}» отклонила предложение союза.".format(clan["name"]))
        await send_clan_diplomacy(message, player, clan)
        return
    # Предложение союза.
    if existing:
        if existing["kind"] == "alliance":
            await message.answer("С «{}» уже союз.".format(target["name"]))
        elif existing["kind"] == "war":
            await message.answer("Сначала заключи мир: «братчина мир {}».".format(target["name"]))
        elif int(existing["requested_by"]) == int(clan["id"]):
            await message.answer("Ты уже предлагал союз «{}».".format(target["name"]))
        else:
            await message.answer("«{}» сама предложила союз. Прими: «братчина союз принять {}».".format(
                target["name"], target["name"]))
        return
    await db.set_diplomacy(clan["id"], tid, "alliance_request", requested_by=int(clan["id"]))
    await notify(int(target["leader_vk_id"]), "🤝 Глава «{}» предлагает союз братчине «{}».\nПринять: «братчина союз принять {}».".format(
        clan["name"], target["name"], clan["name"]))
    await message.answer("✉️ Предложение союза отправлено главе «{}».".format(target["name"]))
    await send_clan_diplomacy(message, player, clan)


async def handle_clan_war(message, player, clan, sub):
    if not may(clan, "diplomacy"):
        await message.answer(deny_text("diplomacy"))
        return
    args = sub.split()
    name = " ".join(args[1:])
    if not name:
        await message.answer("На кого войной?")
        return
    target = await db.get_clan_by_name_ci(name)
    if not target:
        await message.answer("Нет такой братчины.")
        return
    tid = int(target["id"])
    if tid == int(clan["id"]):
        await message.answer("Воевать с самими собой — так себе затея.")
        return
    existing = await db.get_diplomacy(clan["id"], tid)
    if existing and existing["kind"] == "war":
        await message.answer("С «{}» уже идёт война.".format(target["name"]))
        return
    await db.set_diplomacy(clan["id"], tid, "war")
    await notify_clan_members(clan["id"],
                              "⚔ Война с братчиной «{}» объявлена!".format(target["name"]))
    await notify_clan_members(tid, "🔥 Братчина «{}» объявила тебе войну!".format(clan["name"]))
    await send_clan_diplomacy(message, player, clan)


async def handle_clan_peace(message, player, clan, sub):
    if not may(clan, "diplomacy"):
        await message.answer(deny_text("diplomacy"))
        return
    args = sub.split()
    name = " ".join(args[1:])
    if not name:
        await message.answer("С кем мир?")
        return
    target = await db.get_clan_by_name_ci(name)
    if not target:
        await message.answer("Нет такой братчины.")
        return
    tid = int(target["id"])
    existing = await db.get_diplomacy(clan["id"], tid)
    if not existing:
        await message.answer("С «{}» нет ни войны, ни союза.".format(target["name"]))
        return
    await db.remove_diplomacy(clan["id"], tid)
    await notify_clan_members(clan["id"], "🕊 Мир с братчиной «{}» заключён.".format(target["name"]))
    await notify_clan_members(tid, "🕊 Братчина «{}» заключила мир.".format(clan["name"]))
    await send_clan_diplomacy(message, player, clan)


async def handle_clan_donate(message, player, clan, sub):
    args = sub.split()
    if len(args) < 3 or not args[2].isdigit():
        # «братчина взнос» без суммы — показываем экран с готовыми суммами.
        await send_clan_donate_menu(message, player, clan)
        return
    from game.market import RESOURCE_NAMES
    aliases = {v: k for k, v in RESOURCE_NAMES.items()}
    resource = aliases.get(args[1], args[1])
    amount = int(args[2])
    if resource not in RES_ORDER or amount <= 0:
        await message.answer("В казну вносится золото, дерево, еда, камень, железо или серебро.")
        return
    taken = await db.donate_to_clan(player["vk_id"], clan["id"], {resource: amount})
    if not taken:
        room = await db.clan_store_room(clan["id"], {resource: amount})
        if int(room.get(resource, 0)) <= 0:
            await message.answer("💰 Казна полна — взнос не принят.")
        else:
            await message.answer("Не хватает {}.".format(
                RES_TITLES.get(resource, resource).lower()))
        return
    accepted = int(taken.get(resource, 0))
    await db.log_treasury(clan["id"], "donate", player["vk_id"], None, resource, accepted)
    # Взносы не рассылаем всей братчине: это и был тот самый флуд. Кто сколько
    # внёс — видно в «📜 История» казны.
    fresh = await db.get_clan(clan["id"])
    await send_clan_treasury(message, player, fresh)
    if accepted < amount:
        await message.answer("💰 В казну ушло {} из {}: кладовая полна.".format(
            accepted, amount))


async def handle_clan_payout(message, player, clan, sub):
    if not may(clan, "treasury"):
        await message.answer(deny_text("treasury"))
        return
    args = sub.split()
    if len(args) < 4 or not args[1].isdigit() or not args[3].isdigit():
        await message.answer("Формат: «братчина выдать <ID игрока> <ресурс> <количество>»,\nнапример: «братчина выдать 123456789 дерево 100».")
        return
    member_id = int(args[1])
    amount = int(args[3])
    from game.market import RESOURCE_NAMES
    aliases = {v: k for k, v in RESOURCE_NAMES.items()}
    resource = aliases.get(args[2], args[2])
    if resource not in RES_ORDER or amount <= 0:
        await message.answer("Не знаю такого ресурса.")
        return
    member_clan = await db.get_member_clan(member_id)
    if not member_clan or int(member_clan["id"]) != int(clan["id"]):
        await message.answer("Этот игрок не в твоей братчине.")
        return
    if not await db.clan_payout(clan["id"], member_id, {resource: amount}):
        await message.answer("В казне не хватает {}.".format(RES_TITLES.get(resource, resource).lower()))
        return
    await db.log_treasury(clan["id"], "payout", player["vk_id"], member_id, resource, amount)
    # Получателю — личное уведомление, остальным — ничего (запись в «Истории»).
    await notify(member_id, "📦 Тебе выдано из казны братчины: {} {}.".format(
        amount, RES_TITLES.get(resource, resource).lower()))
    fresh = await db.get_clan(clan["id"])
    await send_clan_treasury(message, player, fresh)


async def handle_clan_scroll(message, player, clan, sub):
    if not may(clan, "treasury"):
        await message.answer(deny_text("treasury"))
        return
    from game.scrolls import SCROLLS
    args = sub.split()
    if len(args) < 2:
        await message.answer("Какой свиток? Доступны: {}".format(
            ", ".join(s.title for s in SCROLLS)))
        return
    query = " ".join(args[1:])
    s = None
    if query.isdigit() and 1 <= int(query) <= len(SCROLLS):
        s = SCROLLS[int(query) - 1]
    else:
        q = query.lower()
        s = next((x for x in SCROLLS if x.title.lower() == q or x.title.lower().startswith(q)), None)
    if not s:
        await message.answer("Нет такого свитка: {}".format(", ".join(x.title for x in SCROLLS)))
        return
    now = int(time.time())
    need = [vk for vk in await db.clan_member_ids(clan["id"])
            if not (await db.get_buff_until(vk, s.code) or 0) > now]
    if not need:
        await message.answer("У всех участников «{}» уже действует.".format(s.title))
        return
    if not await db.clan_spend_silver(clan["id"], s.cost):
        await message.answer("В казне не хватает серебра (нужно {}).".format(s.cost))
        return
    await db.log_treasury(clan["id"], "scroll", player["vk_id"], None, "silver", s.cost, s.title)
    until = now + s.hours * 3600
    for vk in need:
        await db.set_buff(vk, s.code, until)
    await notify_clan_members(clan["id"], "📜 Братчина активировала свиток «{}» ({} ч) для всех!".format(s.title, s.hours))
    await message.answer("📜 «{}» активирован для {} участников.".format(s.title, len(need)))
    fresh = await db.get_clan(clan["id"])
    await send_clan_treasury(message, player, fresh)


async def handle_clan_invite(message, player, clan, sub):
    # Кнопка живёт в «🛡 Управление» у главы и старшин — право то же самое.
    # До 21.09 права были только у кнопки: дружинник мог позвать чужого
    # игрока командой «братчина пригласить <ID>».
    if not can_manage_order(clan):
        await message.answer("Приглашать в братчину может глава или старшина.")
        return
    args = sub.split()
    if len(args) < 2 or not args[1].isdigit():
        kb = Keyboard(inline=True)
        kb.row().add(Text("🏠 Главная")).add(Text("Назад"))
        await message.answer(
            "✉️ Приглашение\nКого позвать? Нужен ID игрока.",
            keyboard=kb.get_json())
        await db.set_menu(player["vk_id"], "clan:invite")
        return
    invitee = int(args[1])
    if invitee == int(player["vk_id"]):
        await message.answer("Себя приглашать некуда.")
        return
    if await db.get_member_clan(invitee):
        await message.answer("Этот игрок уже в братчине.")
        return
    if not await db.add_clan_pending(clan["id"], invitee, "invite"):
        await message.answer("Этому игроку уже отправлено приглашение.")
        return
    kb = Keyboard(inline=True)
    kb.row().add(Text("✅ Принять приглашение"))
    kb.row().add(Text("❌ Отклонить приглашение"))
    await notify(invitee,
                 "🤝 Братчина «{}» приглашает тебя вступить.".format(clan["name"]),
                 keyboard=kb.get_json())
    await message.answer("✉️ Приглашение отправлено игроку. Он сам решит, вступать ли.")
    await send_clan_menu(message, player, clan)


async def handle_clan_invite_response(message, player, accept: bool):
    """Ответ приглашённого: принять или отклонить приглашение в братчину."""
    invites = await db.get_pending_for_player(player["vk_id"], "invite")
    if not invites:
        await message.answer("У тебя нет приглашений в братчины.")
        return
    inv = invites[0]
    clan = await db.get_clan(inv["clan_id"])
    await db.remove_clan_pending(inv["id"])
    if not clan:
        await message.answer("Эта братчина уже распущена.")
        return
    if not accept:
        await message.answer("Приглашение в «{}» отклонено.".format(clan["name"]))
        return
    if await db.get_member_clan(player["vk_id"]):
        await message.answer("Ты уже состоишь в братчине.")
        return
    if not await db.join_clan(player["vk_id"], clan["id"]):
        # Членство появилось между проверкой и вступлением: рать не двигаем.
        await message.answer("Ты уже состоишь в другой братчине.")
        return
    await notify_clan_members(clan["id"], "🤝 В братчину «{}» вступил новый участник.".format(clan["name"]))
    await message.answer("🤝 Ты вступил в братчину «{}»!".format(clan["name"]))
    await send_clan_menu(message, player, await db.get_member_clan(player["vk_id"]))


async def handle_clan_apply(message, player, name):
    """Игрок подаёт заявку в братчину по названию."""
    name = (name or "").strip()
    if not name:
        await message.answer("В какую братчину подать заявку?")
        return
    target = await db.get_clan_by_name_ci(name)
    if not target:
        await message.answer("Нет такой братчины.")
        return
    current = await db.get_member_clan(player["vk_id"])
    if current and int(current["id"]) == int(target["id"]):
        await message.answer("Ты уже в этой братчине.")
        return
    if not await db.add_clan_pending(target["id"], player["vk_id"], "apply"):
        await message.answer("Заявка в «{}» уже подана.".format(target["name"]))
        return
    await notify(int(target["leader_vk_id"]),
                 "📥 {} просится в братчину «{}».\nЗаявки: «братчина заявки».".format(
                     player.get("name", "Игрок"), target["name"]))
    await message.answer("📥 Заявка в «{}» отправлена. Глава рассмотрит её.".format(target["name"]))


async def send_clan_requests(message, player, clan):
    """Заявки в братчину: глава и старшины принимают или отклоняют."""
    if not can_manage_order(clan):
        await message.answer("Заявки может принимать глава или старшина.")
        return
    requests = await db.get_clan_pending(clan["id"], "apply")
    lines = ["📥 Заявки в братчину «{}»".format(clan["name"])]
    if not requests:
        lines.append("Пока нет заявок.")
    kb = Keyboard()
    for i, r in enumerate(requests, 1):
        p = await db.get_player(r["vk_id"])
        lines.append("{}. {} ({})".format(i, p["name"] if p else "Игрок", r["vk_id"]))
        kb.row().add(Text("братчина принять заявку {}".format(i))).add(Text("братчина отклонить заявку {}".format(i)))
    kb.row().add(Text("🏠 Главная")).add(Text("Назад"))
    await message.answer("\n".join(lines), keyboard=kb.get_json())
    await db.set_menu(player["vk_id"], "clan:requests")


async def handle_clan_request_action(message, player, clan, sub, accept: bool):
    """Глава/старшина принимает или отклоняет заявку по номеру."""
    if not can_manage_order(clan):
        await message.answer("Заявки может принимать глава или старшина.")
        return
    args = sub.split()
    if len(args) < 3 or not args[-1].isdigit():
        await message.answer("Формат: «братчина принять заявку <номер>».")
        return
    requests = await db.get_clan_pending(clan["id"], "apply")
    idx = int(args[-1]) - 1
    if not (0 <= idx < len(requests)):
        await message.answer("Нет такой заявки.")
        return
    r = requests[idx]
    await db.remove_clan_pending(r["id"])
    if accept:
        if not await db.join_clan(r["vk_id"], clan["id"]):
            await notify(r["vk_id"], "Заявка в «{}» принята, но вступить не вышло.".format(clan["name"]))
            await send_clan_requests(message, player, clan)
            return
        await notify(r["vk_id"], "🤝 Твоя заявка в «{}» принята!".format(clan["name"]))
        await notify_clan_members(clan["id"], "🤝 В братчину вступил новый участник.")
    else:
        await notify(r["vk_id"], "🚫 Твоя заявка в «{}» отклонена.".format(clan["name"]))
    await send_clan_requests(message, player, clan)


async def handle_clan_promote(message, player, clan, sub):
    if not can_manage_order(clan):
        await message.answer("Назначать роли может глава или старшина.")
        return
    args = sub.split()
    if len(args) < 3 or not args[1].isdigit():
        kb = Keyboard(inline=True)
        kb.row().add(Text("🏠 Главная")).add(Text("Назад"))
        await message.answer(
            "🛡 Назначение\n«братчина назначить <ID> старшина» — повысить,\n«братчина назначить <ID> дружинник» — понизить.",
            keyboard=kb.get_json())
        await db.set_menu(player["vk_id"], "clan:promote")
        return
    target = int(args[1])
    new_role = "officer" if args[2].startswith("старшин") else ("member" if args[2].startswith("дружинн") else None)
    if new_role is None:
        await message.answer("Роль: «старшина» или «дружинник».")
        return
    if target == int(player["vk_id"]):
        await message.answer("Себе роль не меняют.")
        return
    members = await db.clan_members_info(clan["id"])
    target_info = next((m for m in members if m["vk_id"] == target), None)
    if not target_info:
        await message.answer("Этот игрок не в твоей братчине.")
        return
    if target_info["role"] == "leader":
        await message.answer("Главу братчины менять нельзя.")
        return
    await db.set_clan_role(target, new_role)
    await notify(target, "🛡 Твоя роль в братчине: {}.".format(ROLE_TITLES[new_role]))
    await send_clan_menu(message, player, clan)


async def handle_clan_kick(message, player, clan, sub):
    if not can_manage_order(clan):
        await message.answer("Исключать из братчины может глава или старшина.")
        return
    args = sub.split()
    if len(args) < 2 or not args[1].isdigit():
        kb = Keyboard(inline=True)
        kb.row().add(Text("🏠 Главная")).add(Text("Назад"))
        await message.answer("🚫 Кого исключить? Нужен ID игрока.", keyboard=kb.get_json())
        await db.set_menu(player["vk_id"], "clan:kick")
        return
    target = int(args[1])
    if target == int(player["vk_id"]):
        await message.answer("Сам себя не исключают.")
        return
    members = await db.clan_members_info(clan["id"])
    target_info = next((m for m in members if m["vk_id"] == target), None)
    if not target_info or target_info["role"] == "leader":
        await message.answer("Такого участника нельзя исключить.")
        return
    if await db.leave_clan(target) is None:
        await message.answer("Этот участник уже не в братчине.")
        return
    await notify(target, "🚫 Тебя исключили из братчины «{}».".format(clan["name"]))
    await notify_clan_members(clan["id"], "🚫 Из братчины исключили {}.".format(target_info["name"]))
    await send_clan_menu(message, player, clan)


async def handle_clan_leave(message, player, clan):
    if _clan_role(clan) == "leader":
        await message.answer("Глава не может выйти: передай власть или распусти братчину.")
        return
    if await db.leave_clan(player["vk_id"]) is None:
        await message.answer("Ты уже не в братчине.")
        return
    await notify_clan_members(clan["id"], "🚪 Из братчины вышел {}.".format(player.get("name", "участник")))
    await send_clan_menu(message, player)


async def handle_clan_disband(message, player, clan, sub):
    if _clan_role(clan) != "leader":
        await message.answer("Распустить братчину может только глава.")
        return
    if "подтвердить" not in sub:
        kb = Keyboard(inline=True)
        kb.row().add(Text("братчина распустить подтвердить"))
        kb.row().add(Text("🏠 Главная")).add(Text("Назад"))
        await message.answer("💥 Распустить братчину «{}»? Все останутся без братчины. Подтверди:".format(clan["name"]), keyboard=kb.get_json())
        await db.set_menu(player["vk_id"], "clan:disband")
        return
    name = clan["name"]
    await db.disband_clan(clan["id"])
    await notify_clan_members(clan["id"], "💥 Братчина «{}» распущена.".format(name))
    await send_clan_menu(message, player)


async def handle_clan_rename(message, player, clan, name):
    """Переименование братчины: глава и серебро из казны (косметика — сток валюты)."""
    from game.balance import CLAN_RENAME_SILVER
    if _clan_role(clan) != "leader":
        await message.answer("Переименовать братчину может только глава.")
        return
    name = (name or "").strip()
    if not name:
        await message.answer("Как назвать братчину?")
        return
    problem = await clan_name_problem(name, own_clan_id=clan["id"])
    if problem:
        await message.answer(problem)
        return
    if not await db.clan_spend_silver(clan["id"], CLAN_RENAME_SILVER):
        await message.answer("Переименование стоит {} серебра из казны братчины.".format(
            CLAN_RENAME_SILVER))
        return
    old_name = clan["name"]
    await db.rename_clan(clan["id"], name)
    await db.log_treasury(clan["id"], "rename", player["vk_id"],
                          resource="silver", amount=CLAN_RENAME_SILVER)
    await notify_clan_members(clan["id"], "✏️ Братчина «{}» переименована в «{}».".format(old_name, name))
    await send_clan_menu(message, player, await db.get_clan(clan["id"]))


# Имя братчины не должно повторять подсказку бота: игроки присылали саму
# инструкцию («Братчина создать <название>») как название, и такое имя потом
# стоит в публичных «🏆 Списках». Братчины, уже созданные с такими именами,
# задним числом не трогаем — у главы есть «переименовать», и это его решение.
NAME_HINTS = ("создать", "название")


async def clan_name_problem(name: str, own_clan_id=None) -> str:
    """Что не так с названием братчины: пустая строка — название годится.

    Проверка одна на создание и переименование: иначе запрет обходится
    парой шагов — создать обычную и тут же переименовать в подсказку.
    """
    name = (name or "").strip()
    if not name or len(name) > 40:
        return "📝 Название должно быть 1–40 символов."
    low = " ".join(name.lower().split())
    if (any(word in low for word in NAME_HINTS)
            or low == "братчина" or low.startswith("братчина ")):
        return ("📝 Это подсказка бота, а не название. Придумай своё: "
                "«братчина создать <название>».")
    existing = await db.get_clan_by_name_ci(name)
    if existing and (own_clan_id is None or int(existing["id"]) != int(own_clan_id)):
        return "📝 Братчина с таким названием уже есть."
    return ""


def clean_clan_name(name: str) -> str:
    """Имя из сообщения: если игрок прислал саму команду, берём из неё название.

    Когда бот ждёт имя, а игрок пишет «братчина создать Дружина», названием
    должна стать «Дружина», а не вся строка — он явно хотел назвать.
    """
    text = (name or "").strip()
    m = re.match(r"^\s*(?:братчина\s+)?создать\s+(.+?)\s*$", text, flags=re.IGNORECASE)
    return m.group(1).strip() if m else text


async def _try_create_clan(message, player, name):
    name = clean_clan_name(name)
    problem = await clan_name_problem(name)
    if problem:
        kb = Keyboard(inline=True)
        kb.row().add(Text("🏠 Главная")).add(Text("Назад"))
        await message.answer(problem, keyboard=kb.get_json())
        await db.set_menu(player["vk_id"], "clan:create")
        return
    try:
        # Заявка одна: второе одновременное «создать» не заведёт второй клан.
        if await db.create_clan(player["vk_id"], name) is None:
            if await db.get_member_clan(player["vk_id"]):
                await message.answer("Ты уже состоишь в братчине.")
            else:
                await message.answer("Такая братчина уже существует.")
            await send_clan_menu(message, player)
            return
        await send_clan_menu(message, player)
    except Exception:
        log.exception("clan create failed")
        await message.answer("Такая братчина уже существует.")


async def begin_input(message, player, kind, prompt, keyboard=None):
    await message.answer(prompt, keyboard=keyboard)
    await db.set_menu(player["vk_id"], "input:" + kind)


async def prompt_clan_name(message, player):
    kb = Keyboard(inline=True)
    kb.row().add(Text("🏠 Главная")).add(Text("Назад"))
    await begin_input(message, player, "clan_name", "📝 Напиши название братчины (1–40 символов).", kb.get_json())


async def handle_clan(message, player, raw):
    raw = (message.text or "").strip()
    command = norm(raw)
    sub = command[len("братчина"):].strip() if command.startswith("братчина") else command
    if sub.startswith("починить") or sub == "чинить членства":
        await handle_clan_fix_memberships(message, player)
        return
    clan = await db.get_member_clan(player["vk_id"])
    if not clan:
        if sub.startswith("создать"):
            m = re.match(r"^\s*(?:братчина\s+)?создать\s+(.+?)\s*$", raw, flags=re.IGNORECASE)
            name = m.group(1).strip() if m else ""
            if not name:
                await prompt_clan_name(message, player)
                return
            await _try_create_clan(message, player, name)
        elif sub.startswith("заявка"):
            await handle_clan_apply(message, player, sub[len("заявка"):].strip())
        elif sub in ("принять приглашение", "отклонить приглашение"):
            await handle_clan_invite_response(message, player, sub == "принять приглашение")
        else:
            await send_clan_menu(message, player)
        return
    role = _clan_role(clan)
    if sub == "" or sub == "меню":
        await send_clan_menu(message, player, clan)
    elif sub.startswith("управлен"):
        await send_clan_manage(message, player, clan)
    elif sub.startswith("чин "):
        await handle_clan_post(message, player, clan, sub)
    elif sub.startswith("чин"):
        await send_clan_posts(message, player, clan)
    elif sub.startswith("казна"):
        await send_clan_treasury(message, player, clan)
    elif sub.startswith("участники"):
        await send_clan_members(message, player, clan)
    elif sub.startswith("история"):
        await send_clan_treasury_log(message, player, clan)
    elif sub.startswith("взнос"):
        await handle_clan_donate(message, player, clan, sub)
    elif sub.startswith("выдать"):
        await handle_clan_payout(message, player, clan, sub)
    elif sub.startswith("свиток"):
        await handle_clan_scroll(message, player, clan, sub)
    elif sub.startswith("выйти"):
        await handle_clan_leave(message, player, clan)
    elif sub.startswith("пригласить"):
        await handle_clan_invite(message, player, clan, sub)
    elif sub.startswith("принять заявку"):
        await handle_clan_request_action(message, player, clan, sub, True)
    elif sub.startswith("отклонить заявку"):
        await handle_clan_request_action(message, player, clan, sub, False)
    elif sub.startswith("заявки"):
        await send_clan_requests(message, player, clan)
    elif sub.startswith("назначить"):
        await handle_clan_promote(message, player, clan, sub)
    elif sub.startswith("исключить"):
        await handle_clan_kick(message, player, clan, sub)
    elif sub.startswith("распустить"):
        await handle_clan_disband(message, player, clan, sub)
    elif sub.startswith("переименовать"):
        m = re.match(r"^\s*(?:братчина\s+)?переименовать\s+(.+?)\s*$", raw, flags=re.IGNORECASE)
        name = m.group(1).strip() if m else ""
        await handle_clan_rename(message, player, clan, name)
    elif sub.startswith("сбор") or sub in ("вступить войском", "создать сбор", "отменить сбор"):
        await handle_rally(message, player, command)
    elif sub in ("предложить союз",):
        await message.answer("С кем союз?")
    elif sub == "объявить войну":
        await message.answer("На кого войной?")
    elif sub == "мир":
        await message.answer("С кем мир?")
    elif sub.startswith("дипломатия"):
        await send_clan_diplomacy(message, player, clan)
    elif sub.startswith("союз"):
        await handle_clan_alliance(message, player, clan, sub)
    elif sub.startswith("война"):
        await handle_clan_war(message, player, clan, sub)
    elif sub.startswith("мир"):
        await handle_clan_peace(message, player, clan, sub)
    else:
        await send_clan_menu(message, player, clan)


async def handle_clan_fix_memberships(message, player, clan=None):
    removed = await db.cleanup_orphan_memberships(player["vk_id"])
    if removed:
        await message.answer("🧹 Членства починены: удалено повреждённых записей — {}.".format(removed))
    else:
        await message.answer("🧹 Повреждённых записей о членстве не нашлось.")
    await send_clan_menu(message, player, clan)
