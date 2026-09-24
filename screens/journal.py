"""Экран «Журнал»: каждое движение добра у игрока — и возврат по записи.

Зачем он нужен. Разбор пропажи («амбары обрезали запас», «караван не дошёл»,
«событие обещало прибавку, а стало меньше») раньше шёл арифметикой событий:
в базе не было следа, куда ушло добро, и потерю приходилось восстанавливать
догадкой. Теперь каждое движение (находка, добыча, трата, десятина, жалование)
ложится строкой: вид дела, ресурс, знак и короткая причина.

Владелец игры (`config.OWNER_IDS`) видит чужой журнал и возвращает по записи:
что ушло — вернётся, что пришло — уйдёт. Возврат сам становится строкой
журнала, а по одной записи он проходит ровно раз (`db.refund_res_log`).
"""
import re
import time

from vkbottle import Keyboard, Text

import config
import db
from screens.commands import norm
from screens.common import RES_TITLES

# Вид движения — короткое имя в строке журнала. Коды ставит движок
# (`db.log_res` и вызовы вокруг него), здесь только подписи.
KINDS = {
    "loot": "⚔ Добыча", "find": "🧭 Находка", "event": "🎲 Событие",
    "quest": "📜 Поручение", "caravan": "🐎 Караван", "kurgan": "⛏ Курган",
    "camp": "🔥 Лагерь", "customs": "🛃 Мыто", "archkurgan": "💀 Архикурган",
    "hire": "⚔ Найм", "dismiss": "💸 Роспуск", "build": "🏗 Стройка",
    "science": "📜 Наука", "market": "🛒 Торг", "tick": "🏠 Город",
    "tithe": "💰 Десятина", "clan": "🤝 Братчина", "raid": "🔥 Разор",
    "slaves": "⛓ Полон", "estate": "🏞 Владение", "gift": "🎁 Дар",
    "city": "🏰 Город", "spend": "💸 Трата", "refund": "↩ Возврат",
}

_PAGE_RE = re.compile(r"[◀▶]?\s*журнал\s+(\d+)\s*/\s*(\d+)\s*[◀▶]?")


def is_owner(vk_id) -> bool:
    return int(vk_id or 0) in config.OWNER_IDS


def resolve_journal_page(command):
    """Номер страницы из подписи кнопки листания; None — это не листание."""
    m = _PAGE_RE.fullmatch((command or "").strip())
    return int(m.group(1)) if m else None


def _entry_line(row) -> str:
    """Строка записи: кто, когда, что и почему — одной строкой."""
    when = time.strftime("%d.%m %H:%M", time.localtime(int(row["ts"])))
    amount = int(row["amount"])
    title = RES_TITLES.get(row["resource"], row["resource"])
    sign = "+" if amount > 0 else "−"
    parts = ["#{}".format(row["id"]), when,
             KINDS.get(row["kind"], row["kind"]),
             "{} {}{}".format(title, sign, abs(amount))]
    if row.get("note"):
        parts.append(str(row["note"]))
    if row.get("refunded"):
        parts.append("возвращено")
    return " · ".join(parts)


def _pager(page, pages) -> Keyboard:
    """Кнопки листания: страница живёт в подписи, старая кнопка тоже работает."""
    kb = Keyboard(inline=True)
    if pages > 1:
        row = kb.row()
        if page > 1:
            row.add(Text("◀ Журнал {}/{}".format(page - 1, pages)))
        if page < pages:
            row.add(Text("Журнал {}/{} ▶".format(page + 1, pages)))
    kb.row().add(Text("Назад"))
    return kb


async def _target(player, args):
    """Чужой игрок по номеру или имени — только для владельца игры."""
    query = (args or "").strip()
    if not query:
        return dict(player), None
    if not is_owner(player["vk_id"]):
        return None, "Чужой журнал открыт только владельцу игры."
    if query.isdigit():
        row = await db.get_player(int(query))
    else:
        row = await db.find_player_by_name(query, exclude_vk=int(player["vk_id"]))
    if not row:
        return None, "Такого игрока не нашёл."
    return dict(row), None


async def send_journal(message, player, page=1, target=None):
    """Журнал движений: свой или чужой (владельцу игры)."""
    who = dict(target or player)
    total = await db.count_res_log(who["vk_id"])
    per = max(1, int(config.RES_LOG_PER_PAGE))
    pages = max(1, (total + per - 1) // per)
    page = min(max(1, int(page or 1)), pages)
    rows = await db.get_res_log(who["vk_id"], limit=per, offset=(page - 1) * per)
    head = "📒 Журнал — «{}»".format(who.get("city_name") or "Новое городище")
    if who["vk_id"] != player["vk_id"]:
        head += " · {}".format(who.get("name") or who["vk_id"])
    lines = [head, "   Страница {} из {} · записей {}".format(page, pages, total)]
    if not rows:
        lines.append("Пока движений не было." if page == 1 else "Дальше пусто.")
    lines.extend(_entry_line(r) for r in rows)
    kb = _pager(page, pages)
    if is_owner(player["vk_id"]):
        kb.row().add(Text("↩ Вернуть по записи"))
    await message.answer("\n".join(lines), keyboard=kb.get_json())
    await db.set_menu(player["vk_id"], "journal:{}".format(who["vk_id"]))


async def handle_journal(message, player, raw):
    """«журнал» и его подкоманды: страница, чужой игрок, возврат по записи.

    Слово команды может прийти и кнопкой («↩ Вернуть по записи»), поэтому
    смотрим не на сырой текст, а на то, во что его разворачивает norm: у кнопки
    и у набранной команды получается один и тот же вид дела.
    """
    text = (raw or "").strip()
    parts = text.split()
    if norm(text).startswith("журнал"):
        rest = text.split(None, 1)
        text = rest[1] if len(rest) > 1 else ""
    if norm(text).startswith("вернуть"):
        # Номер может быть после слова («вернуть 12») — берём то, что число.
        entry = next((t for t in text.split()[1:] if t.isdigit()), "")
        if entry:
            await try_refund(message, player, entry)
        else:
            await prompt_refund(message, player)
        return
    target, err = await _target(player, text)
    if err:
        await message.answer("📒 {}".format(err))
        return
    await send_journal(message, player, 1, target)


async def handle_journal_page(message, player, page):
    """Кнопка листания: тот же журнал, что открыт — свой или чужой у владельца."""
    menu = str(player.get("menu") or "")
    target = None
    if menu.startswith("journal:"):
        other = menu.split(":", 1)[1]
        if (other.isdigit() and int(other) != int(player["vk_id"])
                and is_owner(player["vk_id"])):
            row = await db.get_player(int(other))
            target = dict(row) if row else None
    await send_journal(message, player, page, target)


async def try_refund(message, player, entry_id):
    """Возврат по записи журнала: только владелец игры."""
    if not is_owner(player["vk_id"]):
        await message.answer("📒 Возврат по журналу — дело владельца игры.")
        return
    if not str(entry_id).strip().isdigit():
        await message.answer("📒 Назови номер записи — он стоит в строке журнала.")
        return
    res = await db.refund_res_log(int(entry_id))
    if not res.get("ok"):
        await message.answer("📒 Не вышло: {}".format(res.get("why") or "неизвестно"))
        return
    row = res["row"]
    who = await db.get_player(int(row["vk_id"]))
    amount = int(row["amount"])
    title = RES_TITLES.get(row["resource"], row["resource"])
    city = ((dict(who).get("city_name") if who else None)
            or str(row["vk_id"]))
    verb = "снято" if amount > 0 else "возвращено"
    lines = ["📒 Возврат по записи #{} — «{}»".format(int(entry_id), city),
             "   {} {}: {}".format(title, amount, verb)]
    left = res.get("left") or {}
    if left:
        lines.append("   Не всё: {}".format(", ".join(
            "{} {}".format(RES_TITLES.get(r, r), v) for r, v in left.items())))
    await message.answer("\n".join(lines))
    await send_journal(message, player, 1, dict(who) if who else None)


async def prompt_refund(message, player):
    """Кнопка «↩ Вернуть по записи»: спрашиваем номер ответом."""
    kb = Keyboard(inline=True).row().add(Text("Назад"))
    await message.answer("📒 Номер записи из журнала?", keyboard=kb.get_json())
    await db.set_menu(player["vk_id"], "input:journal_refund")


async def handle_refund_input(message, player, raw):
    """Ответ на вопрос о номере записи: пусто — вернуться в журнал."""
    text = (raw or "").strip()
    if not text.isdigit():
        await message.answer("📒 Нужен номер записи — он стоит в строке журнала.")
        return
    await try_refund(message, player, text)
