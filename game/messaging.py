"""Отправка уведомлений игрокам через VK и их сохранение в «Вестях»."""

import time

from vkbottle import Keyboard, Text

import config
import db
from runtime import bot, log

_notification_last_sent = {}


async def notify(vk_id, text, kind="general", keyboard=None):
    global _notification_last_sent
    # Запись всегда попадает в «Вести» — даже если VK-отправку придержит
    # частотный лимит. Так важные исходы (захват владения, бой) не теряются.
    if len(text) > 4000:
        text = text[:4000] + "\n… (полная версия в «Вестях»)"
    await db.add_notification(vk_id, text)
    now = time.monotonic()
    key = (int(vk_id), kind)
    last = _notification_last_sent.get(key, 0.0)
    if now - last < config.NOTIFY_MIN_INTERVAL_SEC:
        return False
    _notification_last_sent[key] = now
    # Защита от неограниченного роста: держим записи только последних минут.
    if len(_notification_last_sent) > 2000:
        cutoff = now - 600
        for k in [k for k, t in _notification_last_sent.items() if t < cutoff]:
            del _notification_last_sent[k]
    try:
        await bot.api.messages.send(peer_id=int(vk_id), message=text,
                                    keyboard=keyboard or "",
                                    random_id=int(time.time() * 1000) % 2147483647)
    except Exception as exc:
        log.warning("notify failed for %s: %s", vk_id, exc)
    return True


# Что из отчёта о бое идёт в короткое уведомление. Расстановка ратей, картина
# сечи и летопись ходов остаются за кнопкой «Полный отчёт»: в сообщении игроку
# нужно главное — чем кончилось, что потерял, сколько уцелело и что везёт обоз.
_DIGEST_HEADS = (
    "наши силы:", "наша оборона:", "наши:", "наша рать:", "воины:",
    "причина:", "⚔ потери:", "💚 лекари", "⚔ итог:", "📦 ", "💰 ", "⛓ ",
    # Взятие города без боя: потерь нет, а «рать вошла целым строем» — это и есть
    # уцелевшие, поэтому строка идёт в дайджест, а не теряется за многоточием.
    "⚔ рать вошла", "⚔ рать неприятеля вошла",
)


def _truncate_report(text: str, max_lines: int) -> str:
    """Первые max_lines строк отчёта + многоточие, если он длиннее."""
    lines = text.splitlines()
    if len(lines) <= max_lines:
        return text
    return "\n".join(lines[:max_lines]) + "\n…"


# Стена стоит в «условиях боя» отдельной строкой — и в коротком уведомлении
# она нужна: по ней и понятно, почему приступ не удался. Продолжения за ней не
# тянем: там начинается перечень модификаторов, он для полного отчёта.
_WALL_HEAD = "🏰 "


def _short_report(text: str, max_lines: int = 12) -> str:
    """Короткое уведомление о бое: исход, силы, потери, уцелевшие, добыча.

    Раньше брались первые 8 строк отчёта — а туда попадали зачин и вся
    расстановка ратей: сообщение тонуло в родах войск, а потери, итог и обоз
    оставались только в полном отчёте. Теперь строки отбираются по смыслу,
    а если это вовсе не боевой отчёт (ничего не опознали) — отдаём начало.
    """
    lines = text.splitlines()
    if not lines:
        return text
    picked = [lines[0]]  # вердикт боя — исход всегда первым
    i = 1
    while i < len(lines):
        low = lines[i].strip().lower()
        if low.startswith(_WALL_HEAD):
            picked.append(lines[i])
            i += 1
            continue
        if any(low.startswith(head) for head in _DIGEST_HEADS):
            picked.append(lines[i])
            i += 1
            # Продолжения длинных перечней идут с отступом в два пробела.
            while i < len(lines) and lines[i].startswith("  ") and lines[i].strip():
                picked.append(lines[i])
                i += 1
            continue
        i += 1
    if len(picked) == 1:
        return _truncate_report(text, max_lines)
    if len(picked) > max_lines:
        picked = picked[:max_lines]
    if len(picked) < len(lines):
        picked.append("…")
    return "\n".join(picked)


def kb_battle_detail(entry_id: int = 0):
    """Кнопка «Разбор боя»: открывает полный отчёт за этой записью «Вестей»."""
    kb = Keyboard().row()
    kb.add(Text("📜 Разбор боя {}".format(entry_id) if entry_id else "📜 Разбор боя"))
    return kb.get_json()


async def notify_battle(vk_id, text, entry_id=0, card=None):
    """Уведомление о бое: карточка боя плюс кнопка «Разбор боя».

    Карточка приходит готовой от того, кто решал бой: у него на руках отчёт,
    а у карточки свой язык — исход, причина, силы, стена, строй, потери, добыча.
    Полный отчёт (расстановка, фазы боя со строем и убылью, события) не
    теряется: он лежит в «Вестях» за кнопкой. Без карточки отправляем прежний
    дайджест — так короткие вести остальных боёв ничего не теряют.
    """
    body = card or _short_report(text)
    kb = kb_battle_detail(entry_id) if entry_id else None
    await notify(vk_id, body, kind="battle", keyboard=kb)


async def notify_clan_members(clan_id, text):
    for vk_id in await db.clan_member_ids(clan_id):
        await notify(vk_id, text)


async def notify_rally_participants(clan_id, text, target_kind="rally"):
    """Только те, кто в сборе: уже на месте или ещё идёт к точке.

    Общая рассылка братчине зовёт в сбор, а вступившим нужно знать, кто ещё
    зашёл, — иначе состав меняется молча. target_kind различает ратный сбор на
    город ('rally') и сбор против Архикургана ('arch_rally').
    """
    ids = set()
    if target_kind == "arch_rally":
        rally = await db.get_arch_rally(clan_id)
    else:
        rally = await db.get_rally(clan_id)
    for c in (rally or {}).get("contributions", []):
        ids.add(int(c["vk"]))
    for m in await db.get_rally_marches(clan_id, target_kind):
        ids.add(int(m["vk_id"]))
    for vk_id in ids:
        await notify(vk_id, text)
