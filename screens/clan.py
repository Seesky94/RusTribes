"""Братчина: меню, казна, участники, дипломатия, приглашения и роли."""

import re
import time

from vkbottle import Keyboard, Text

import config
import db
from runtime import log
from game.messaging import notify, notify_clan_members
from screens.commands import norm
from screens.common import RES_TITLES, RES_ORDER, EMOJI
from screens.rally import handle_rally

ROLE_TITLES = {"leader": "глава", "officer": "старшина", "member": "дружинник"}


def _clan_role(clan):
    return clan["member_role"] if "member_role" in clan.keys() else "member"


def kb_clan_main(role):
    """Главный экран братчины: 3–4 коротких кнопки в ряд, без дублей.

    Раньше здесь висели и «Казна», и «Взнос», и управление казной — одни и те же
    действия в двух местах. Теперь на главном только разделы, а казна живёт
    в своём экране.
    """
    kb = Keyboard()
    kb.row().add(Text("💰 Казна")).add(Text("👥 Участники")).add(Text("⚔ Ратный сбор"))
    kb.row().add(Text("🤝 Дипломатия")).add(Text("📜 История")).add(Text("🚪 Выйти"))
    if role in ("leader", "officer"):
        kb.row().add(Text("✉️ Пригласить")).add(Text("📥 Заявки")).add(Text("🛡 Назначить"))
        kb.row().add(Text("🚫 Исключить"))
    if role == "leader":
        kb.row().add(Text("✏️ Переименовать братчину")).add(Text("💥 Распустить"))
    kb.row().add(Text("Назад"))
    return kb


async def send_clan_menu(message, player, clan=None):
    clan = clan or await db.get_member_clan(player["vk_id"])
    if not clan:
        kb = Keyboard(inline=True)
        kb.row().add(Text("✍️ Создать братчину"))
        orphaned = await db.count_orphan_memberships(player["vk_id"])
        txt = "🤝 Ты пока не в братчине.\n\n"
        txt += "Создай свою: нажми кнопку или напиши «братчина создать <название>»."
        if orphaned:
            txt += "\n\n⚠ Найдены повреждённые записи о твоих членствах ({}) — нажми «Починить», и я удалю их одной командой.".format(orphaned)
            kb.row().add(Text("🧹 Починить членства"))
        await message.answer(txt, keyboard=kb.get_json())
        await db.set_menu(player["vk_id"], "clan:main")
        return
    role = _clan_role(clan)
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
    treas = [(r, int(clan[r] or 0)) for r in RES_ORDER if int(clan[r] or 0) > 0]
    if treas:
        lines.append("💰 В казне: {}".format(", ".join(
            "{} {}".format(EMOJI.get(r, "•"), v) for r, v in treas[:4])))
    else:
        lines.append("💰 Казна пуста.")
    kb = kb_clan_main(role)
    await message.answer("\n".join(lines), keyboard=kb.get_json())
    await db.set_menu(player["vk_id"], "clan:main")


async def send_clan_treasury(message, player, clan):
    """Казна: только остаток и входы в действия — без само-ссылок и дублей.

    Раньше здесь были и кнопка «Казна» (на экране казны!), и четыре длинные
    кнопки-команды, и «Выдать» дублировался с главным меню. Теперь взнос идёт
    на свой экран с короткими подписями.
    """
    role = _clan_role(clan)
    lines = ["💰 Казна братчины «{}»".format(clan["name"])]
    treas = {r: int(clan[r] or 0) for r in RES_ORDER}
    if not any(treas.values()):
        lines.append("Казна пуста — пополни её взносом.")
    else:
        for r in RES_ORDER:
            if treas[r]:
                lines.append("  {} {}: {}".format(EMOJI.get(r, "•"), RES_TITLES[r], treas[r]))
    lines.append("\n📦 Взнос — на экран взносов; 📜 История — кто что вносил и получал.")
    if role in ("leader", "officer"):
        lines.append("💸 Выдать и 🎁 Свиток для всех — здесь же, кнопками ниже.")
    kb = Keyboard(inline=True)
    kb.row().add(Text("📦 Взнос")).add(Text("📜 История"))
    if role in ("leader", "officer"):
        kb.row().add(Text("📤 Выдать")).add(Text("📜 Свиток для всех"))
    kb.row().add(Text("Назад"))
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
        "Жми кнопку или пиши «братчина взнос дерево 100» — любое число.",
    ]
    kb = Keyboard(inline=True)
    for i, (res, amount) in enumerate(DONATE_PRESETS):
        if i % 3 == 0:
            kb.row()
        kb.add(Text("📦 {} {}".format(RES_TITLES[res], amount)))
    kb.row().add(Text("💰 Казна")).add(Text("Назад"))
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
        else:
            lines.append("• {}".format(r.get("note") or r["kind"]))
    if tithe:
        lines.append("")
        lines.extend(tithe)
    kb = Keyboard(inline=True)
    kb.row().add(Text("Назад"))
    await message.answer("\n".join(lines), keyboard=kb.get_json())
    await db.set_menu(player["vk_id"], "clan:treasury_log")


async def send_clan_members(message, player, clan):
    members = await db.clan_members_info(clan["id"])
    lines = ["👥 Участники братчины «{}»:".format(clan["name"])]
    for m in members:
        lines.append("• {} — {} ({})".format(
            m["name"], ROLE_TITLES.get(m["role"], "дружинник"), m["city_name"] or "—"))
    kb = Keyboard(inline=True)
    kb.row().add(Text("Назад"))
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
            lines.append("⚔ Война с «{}» — атака против неё +{}%".format(
                r["name"], int((config.WAR_ATTACK_BONUS - 1) * 100)))
        elif r["kind"] == "alliance":
            lines.append("🤝 Союз с «{}» — нападать друг на друга нельзя".format(r["name"]))
        else:
            lines.append("✉️ «{}» предлагает союз".format(r["name"]))
    lines.append("\nКоманды главы:")
    lines.append("• «братчина союз <название>» — предложить союз")
    lines.append("• «братчина война <название>» — объявить войну")
    lines.append("• «братчина мир <название>» — заключить мир")
    kb = Keyboard(inline=True)
    if role == "leader":
        kb.row().add(Text("🤝 Предложить союз")).add(Text("⚔ Объявить войну")).add(Text("🕊 Мир"))
        for r in rels:
            if r["kind"] == "alliance_request" and int(r["requested_by"]) != int(clan["id"]):
                # Кнопки несут настоящую команду: раньше они слали «🤝 Принять союз X»,
                # а такой команды роутер не знал — кнопка молчала.
                kb.row().add(Text("братчина союз принять {}".format(r["name"])))
                kb.row().add(Text("братчина союз отклонить {}".format(r["name"])))
    kb.row().add(Text("Назад"))
    await message.answer("\n".join(lines), keyboard=kb.get_json())
    await db.set_menu(player["vk_id"], "clan:diplomacy")


async def handle_clan_alliance(message, player, clan, sub):
    role = _clan_role(clan)
    if role != "leader":
        await message.answer("Только глава братчины ведёт дипломатию.")
        return
    args = sub.split()
    action = args[1] if len(args) > 1 else "предложить"
    if action in ("принять", "отклонить"):
        name = " ".join(args[2:]) if len(args) > 2 else ""
    else:
        action = "предложить"
        name = " ".join(args[1:])
    if not name:
        await message.answer("Напиши «братчина союз <название>» — предложить,\n«братчина союз принять <название>» — принять.")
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
            await message.answer("Ты уже предлагал союз «{}» — жди ответа.".format(target["name"]))
        else:
            await message.answer("«{}» сама предложила союз — прими: «братчина союз принять {}».".format(
                target["name"], target["name"]))
        return
    await db.set_diplomacy(clan["id"], tid, "alliance_request", requested_by=int(clan["id"]))
    await notify(int(target["leader_vk_id"]), "🤝 Глава «{}» предлагает союз братчине «{}».\nПринять: «братчина союз принять {}».".format(
        clan["name"], target["name"], clan["name"]))
    await message.answer("✉️ Предложение союза отправлено главе «{}».".format(target["name"]))
    await send_clan_diplomacy(message, player, clan)


async def handle_clan_war(message, player, clan, sub):
    role = _clan_role(clan)
    if role != "leader":
        await message.answer("Только глава братчины объявляет войну.")
        return
    args = sub.split()
    name = " ".join(args[1:])
    if not name:
        await message.answer("Напиши «братчина война <название>».")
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
    await notify_clan_members(clan["id"], "⚔ Война с братчиной «{}» объявлена! Атака против неё +{}%.".format(
        target["name"], int((config.WAR_ATTACK_BONUS - 1) * 100)))
    await notify_clan_members(tid, "🔥 Братчина «{}» объявила вам войну!".format(clan["name"]))
    await send_clan_diplomacy(message, player, clan)


async def handle_clan_peace(message, player, clan, sub):
    role = _clan_role(clan)
    if role != "leader":
        await message.answer("Только глава братчины заключает мир.")
        return
    args = sub.split()
    name = " ".join(args[1:])
    if not name:
        await message.answer("Напиши «братчина мир <название>».")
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
    if not await db.donate_to_clan(player["vk_id"], clan["id"], {resource: amount}):
        await message.answer("Не хватает {}.".format(RES_TITLES.get(resource, resource).lower()))
        return
    await db.log_treasury(clan["id"], "donate", player["vk_id"], None, resource, amount)
    # Взносы не рассылаем всей братчине: это и был тот самый флуд. Кто сколько
    # внёс — видно в «📜 Истории» казны.
    fresh = await db.get_clan(clan["id"])
    await send_clan_treasury(message, player, fresh)


async def handle_clan_payout(message, player, clan, sub):
    role = _clan_role(clan)
    if role not in ("leader", "officer"):
        await message.answer("Только глава и старшины распоряжаются казной.")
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
    role = _clan_role(clan)
    if role not in ("leader", "officer"):
        await message.answer("Только глава и старшины покупают свитки братчине.")
        return
    from game.scrolls import SCROLLS
    args = sub.split()
    if len(args) < 2:
        await message.answer("Напиши: «братчина свиток <название или номер>».\nДоступны: {}".format(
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
    args = sub.split()
    if len(args) < 2 or not args[1].isdigit():
        kb = Keyboard(inline=True)
        kb.row().add(Text("Назад"))
        await message.answer(
            "✉️ Приглашение\nНапиши: «братчина пригласить <ID игрока>» — "
            "игрок получит приглашение.\n\n"
            "Свой ID можно узнать в «Настройки → Техническое».",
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
        await message.answer("Этому игроку уже отправлено приглашение — жди его решения.")
        return
    kb = Keyboard(inline=True)
    kb.row().add(Text("✅ Принять приглашение"))
    kb.row().add(Text("❌ Отклонить приглашение"))
    await notify(invitee,
                 "🤝 Братчина «{}» приглашает тебя вступить.\n"
                 "Напиши «братчина принять приглашение» или нажми кнопку.".format(clan["name"]),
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
    await message.answer("🤝 Ты вступил в братчину «{}»! Напиши «братчина», чтобы открыть её.".format(clan["name"]))
    await send_clan_menu(message, player, await db.get_member_clan(player["vk_id"]))


async def handle_clan_apply(message, player, name):
    """Игрок подаёт заявку в братчину по названию."""
    name = (name or "").strip()
    if not name:
        await message.answer("Напиши: «братчина заявка <название>».")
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
        await message.answer("Заявка в «{}» уже подана — жди решения главы.".format(target["name"]))
        return
    await notify(int(target["leader_vk_id"]),
                 "📥 {} просится в братчину «{}».\nЗаявки: «братчина заявки».".format(
                     player.get("name", "Игрок"), target["name"]))
    await message.answer("📥 Заявка в «{}» отправлена. Глава рассмотрит её.".format(target["name"]))


async def send_clan_requests(message, player, clan):
    """Заявки в братчину: глава и старшины принимают или отклоняют."""
    if _clan_role(clan) not in ("leader", "officer"):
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
    kb.row().add(Text("Назад"))
    await message.answer("\n".join(lines), keyboard=kb.get_json())
    await db.set_menu(player["vk_id"], "clan:requests")


async def handle_clan_request_action(message, player, clan, sub, accept: bool):
    """Глава/старшина принимает или отклоняет заявку по номеру."""
    if _clan_role(clan) not in ("leader", "officer"):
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
        await notify(r["vk_id"], "🤝 Твоя заявка в «{}» принята! Напиши «братчина».".format(clan["name"]))
        await notify_clan_members(clan["id"], "🤝 В братчину вступил новый участник.")
    else:
        await notify(r["vk_id"], "🚫 Твоя заявка в «{}» отклонена.".format(clan["name"]))
    await send_clan_requests(message, player, clan)


async def handle_clan_promote(message, player, clan, sub):
    args = sub.split()
    if len(args) < 3 or not args[1].isdigit():
        kb = Keyboard(inline=True)
        kb.row().add(Text("Назад"))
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
    args = sub.split()
    if len(args) < 2 or not args[1].isdigit():
        kb = Keyboard(inline=True)
        kb.row().add(Text("Назад"))
        await message.answer("🚫 Исключение\nНапиши: «братчина исключить <ID игрока>».", keyboard=kb.get_json())
        await db.set_menu(player["vk_id"], "clan:kick")
        return
    target = int(args[1])
    if target == int(player["vk_id"]):
        await message.answer("Сам себя не исключают — выйди через «братчина выйти».")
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
    await notify_clan_members(clan["id"], "🚫 Из братчины исключили {}".format(target_info["name"]))
    await send_clan_menu(message, player, clan)


async def handle_clan_leave(message, player, clan):
    if _clan_role(clan) == "leader":
        await message.answer("Глава не может выйти: передай власть или распусти братчину.")
        return
    if await db.leave_clan(player["vk_id"]) is None:
        await message.answer("Ты уже не в братчине.")
        return
    await notify_clan_members(clan["id"], "🚪 Из братчины вышел {}".format(player.get("name", "участник")))
    await send_clan_menu(message, player)


async def handle_clan_disband(message, player, clan, sub):
    if _clan_role(clan) != "leader":
        await message.answer("Распустить братчину может только глава.")
        return
    if "подтвердить" not in sub:
        kb = Keyboard(inline=True)
        kb.row().add(Text("братчина распустить подтвердить"))
        kb.row().add(Text("Назад"))
        await message.answer("💥 Распустить братчину «{}»? Все участники потеряют братчину. Подтверди:".format(clan["name"]), keyboard=kb.get_json())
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
        await message.answer("Напиши: «братчина переименовать <название>».")
        return
    if len(name) > 40:
        await message.answer("Название должно быть не длиннее 40 символов.")
        return
    existing = await db.get_clan_by_name_ci(name)
    if existing and int(existing["id"]) != int(clan["id"]):
        await message.answer("Братчина с таким названием уже существует.")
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


async def _try_create_clan(message, player, name):
    name = (name or "").strip()
    if not name or len(name) > 40:
        kb = Keyboard(inline=True)
        kb.row().add(Text("Назад"))
        await message.answer("📝 Название должно быть 1–40 символов.", keyboard=kb.get_json())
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
    kb.row().add(Text("Назад"))
    await begin_input(message, player, "clan_name", "📝 Напиши название братчины: «братчина создать <название>» (1–40 символов).", kb.get_json())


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
        await message.answer("Напиши: «братчина союз <название братчины>».")
    elif sub == "объявить войну":
        await message.answer("Напиши: «братчина война <название братчины>».")
    elif sub == "мир":
        await message.answer("Напиши: «братчина мир <название братчины>».")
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
        await message.answer("🧹 Повреждённых записей о членстве не нашлось — всё в порядке.")
    await send_clan_menu(message, player, clan)