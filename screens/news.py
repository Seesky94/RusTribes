"""Экраны «Вести» (летопись и известия).

Вынесено из main.py: список летописи/известий и полный отчёт конкретной записи.
"""
import time

from vkbottle import Keyboard, Text

import config
import db
from game import textfmt

# Виды записей, у которых полный текст — разбор сечи. У курганов, набегов
# ватаг и захвата владений он свой, и звать его «разбором боя» нельзя: в вести
# о кургане ни строя, ни потерь врага.
_BATTLE_KINDS = ("attack", "meet", "intercept",
                 "rally", "camp_destroy", "archkurgan")


def _report_hidden(kind: str) -> bool:
    """Спрятан ли разбор этой записи.

    Разбор сечи собирается и лежит в летописи, но игроку показывается только
    карточка боя — пока разбор не станет понятнее (`config.SHOW_FULL_REPORT`).
    У курганов, набегов и захвата владений свой короткий текст, и он на месте.
    """
    return kind in _BATTLE_KINDS and not config.SHOW_FULL_REPORT


def _full_head(kind: str) -> str:
    """Заголовок перед полным текстом — по роду дела."""
    return ("📜 Разбор боя — последний:" if kind in _BATTLE_KINDS
            else "📜 Последнее дело — целиком:")


async def send_notifications_menu(message, player):
    history = await db.get_history(player["vk_id"])
    rows = await db.get_notifications(player["vk_id"])
    unread = await db.unread_notifications_count(player["vk_id"])
    lines = ["📜 Вести — летопись и известия"]
    if history:
        # Последнее дело показываем целиком, остальное — кратко. Разбор сечи
        # целиком не показываем вовсе — он ждёт своей переработки.
        latest = next((h for h in history
                       if h.get("full_text") and not _report_hidden(h.get("kind") or "")), None)
        if latest:
            lines.append("\n" + _full_head(latest.get("kind") or ""))
            # Полная весть обычно начинается своим значком и зачином; заголовок
            # перед ней повторял бы тот же значок второй строкой.
            if not (latest["full_text"] or "").startswith(latest.get("icon", "•")):
                lines.append("{} {}".format(latest.get("icon", "•"), latest["title"]))
            lines.append(latest["full_text"])
        lines.append("\n🏛 Летопись (бои и походы):")
        for h in history:
            if h.get("id") == (latest.get("id") if latest else None):
                continue
            _t = h["title"]
            if h.get("result"):
                # В заголовках многих дел уже стоит тире («Бой за «Авернон» —
                # город взят»); второе подряд читалось как оборванная строка.
                _t += (" · " if " — " in _t else " — ") + h["result"]
            lines.append("{} {}".format(h.get("icon", "•"), _t))
    if rows:
        lines.append("\n📨 Известия:")
        for row in reversed(rows):
            lines.append("• {}".format(row["text"]))
    if not history and not rows:
        lines.append("Пока пусто: ни вести, ни боя.")
    if unread:
        lines.append("\n🔔 Непрочитанных: {}".format(unread))
    kb = Keyboard()
    kb.row().add(Text("🧹 Очистить известия")).row().add(Text("🏠 Главная")).add(Text("Назад"))
    await db.mark_notifications_read(player["vk_id"])
    await message.answer("\n".join(lines), keyboard=kb.get_json())
    # Важно: выставляем собственное меню, иначе «Назад» (например, после просмотра
    # полного отчёта — menu осталось history:N) зацикливалось на самих «Вестях».
    await db.set_menu(player["vk_id"], "notifications")


async def send_digest_details(message, player, kind):
    """Раскрыть свёрнутую весть дня: каждый случай целиком.

    В «Вестях» такой случай — одна строка (`game/digest`), но за ней стоят
    настоящие бои и раскопки: игрок нажал «Разобрать» и читает их подряд,
    как читал бы отдельные вести. Время у каждой — местное, без даты: это
    всё сегодняшнее.
    """
    from game import digest
    since = digest.day_start()
    hist_kind = digest.HISTORY_KIND.get(kind, kind)
    entries = [h for h in await db.get_history(player["vk_id"], 50)
               if h.get("kind") == hist_kind
               and int(h.get("created_at") or 0) >= since]
    if not entries:
        await message.answer("За сегодня таких вестей нет.")
        return
    head = ("🛡 Набеги ватаги за день" if kind == digest.RAID
            else "⛏ Курганы за день")
    lines = ["{} — {}".format(head, len(entries))]
    for h in reversed(entries):
        when = time.strftime("%H:%M", time.localtime(int(h["created_at"])))
        lines.append("\n{} {} {}".format(when, h.get("icon", "•"), h["title"]))
        body = h.get("full_text") or h.get("result") or ""
        if body:
            lines.append(body)
    kb = Keyboard().row().add(Text("🏠 Главная")).add(Text("Назад")).get_json()
    parts = textfmt.split_message("\n".join(lines))
    for i, part in enumerate(parts):
        await message.answer(part, keyboard=kb if i == len(parts) - 1 else "")
    await db.set_menu(player["vk_id"], "digest:{}".format(kind))


async def send_history_entry(message, player, entry_id):
    """Полный отчёт конкретной записи летописи (кнопка из уведомления о бое)."""
    h = await db.get_history_entry(int(entry_id), player["vk_id"])
    if not h:
        await message.answer("Запись не найдена в летописи.")
        return
    lines = ["📜 {} {}".format(h.get("icon", "•"), h["title"])]
    if h.get("full_text") and not _report_hidden(h.get("kind") or ""):
        lines.append(h["full_text"])
    elif h.get("result"):
        lines.append(h["result"])
    else:
        lines.append("Подробностей нет.")
    kb = Keyboard().row().add(Text("🏠 Главная")).add(Text("Назад")).get_json()
    await message.answer("\n".join(lines), keyboard=kb)
    await db.set_menu(player["vk_id"], "history:{}".format(entry_id))
