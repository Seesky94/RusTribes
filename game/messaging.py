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


def _short_report(text: str, max_lines: int = 8) -> str:
    """Первые max_lines строк отчёта + многоточие, если он длиннее."""
    lines = text.splitlines()
    if len(lines) <= max_lines:
        return text
    return "\n".join(lines[:max_lines]) + "\n…"


def kb_full_report(entry_id: int = 0):
    kb = Keyboard().row()
    kb.add(Text("📜 Полный отчёт {}".format(entry_id) if entry_id else "📜 Полный отчёт"))
    return kb.get_json()


async def notify_battle(vk_id, text, entry_id=0):
    """Уведомление о бое: только первые 8 строк + кнопка «Полный отчёт»."""
    short = _short_report(text)
    kb = kb_full_report(entry_id) if len(text.splitlines()) > 8 else None
    await notify(vk_id, short, kind="battle", keyboard=kb)


async def notify_clan_members(clan_id, text):
    for vk_id in await db.clan_member_ids(clan_id):
        await notify(vk_id, text)