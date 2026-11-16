"""Отправка уведомлений игрокам через VK и их сохранение в «Вестях»."""

import time

from vkbottle import Keyboard, Text

import config
import db
from runtime import bot, log, SILENT

_notification_last_sent = {}

# Игроки, закрывшие сообщения от бота: vk_id -> до какого времени молчать.
# Кэш в памяти рядом с базой: свиперы рассылают пачками, и ходить в базу на
# каждое донесение незачем. Таблица живёт, чтобы молчание переживало перезапуск.
_notify_muted = {}


async def _is_muted(vk_id: int) -> bool:
    """Молчим ли мы этому игроку после отказа VK."""
    until = _notify_muted.get(vk_id)
    if until is None:
        until = await db.get_notify_mute(vk_id)
        _notify_muted[vk_id] = until
    return until > int(time.time())


def _refusal(exc) -> bool:
    """Отказ «нельзя писать этому игроку» — не то же, что сбой сети.

    VK отвечает на закрытые сообщения ошибкой 901 (или 902 — «пользователь
    заблокирован») с текстом без кода. Сеть, таймаут и прочие беды сюда не
    попадают: их бессмысленно запоминать надолго.
    """
    if getattr(exc, "code", None) in (901, 902):
        return True
    text = str(exc).lower()
    return any(mark in text for mark in
               ("without permission", "is blocked", "permission to write"))


async def clear_notify_mute(vk_id: int) -> bool:
    """Игрок написал сам — значит, написать ему снова можно."""
    vk_id = int(vk_id)
    _notify_muted.pop(vk_id, None)
    if await db.clear_notify_mute(vk_id):
        log.info("notify: молчание для %s снято", vk_id)
        return True
    return False


def _num(value) -> str:
    """Число без хвоста «.0»: 500, а не 500.0."""
    value = float(value)
    if abs(value - round(value)) < 0.001:
        return str(int(round(value)))
    return "{:.1f}".format(value)


def res_text(res: dict) -> str:
    """«Дерево +500, Камень +120» — добро строкой, как его зовут вести.

    Одна мера на все донесения о караванах: сколько добра вышло, сколько дошло
    и сколько вернулось — чтобы игрок сверял числа, а не догадывался.
    """
    from screens.common import RES_TITLES
    return ", ".join("{} +{}".format(RES_TITLES.get(r, r), _num(v))
                     for r, v in (res or {}).items() if v)


def overflow_line(left: dict, who: str = "") -> str:
    """Строка вести о том, что в амбары не влезло (пусто — всё влезло).

    Одна формулировка на все вести о добыче: находка, курган, поход, караван.
    Добро сверх вместимости не пропадает молча — игрок узнаёт об этом из той
    же вести, что и о добыче, а не ищет в журнале ресурсов. Имя хозяина
    амбаров называют там, где весть читает вся дружина.
    """
    if not left:
        return ""
    # «Не уместилось» стоит перед перечнем: после него глагол согласовывался
    # с первым ресурсом и давал «Еда +122 не уместилось».
    return "📦 Амбары полны{} — не уместилось: {}".format(
        " у «{}»".format(who) if who else "", res_text(left))


async def notify(vk_id, text, kind="general", keyboard=None):
    """Весть в «Вести» и в чат — обычный путь для всего, что случается разово.

    Запись всегда попадает в «Вести» ЦЕЛИКОМ — даже если VK-отправку придержит
    частотный лимит. Так важные исходы (захват владения, бой) не теряются.
    Резать нельзя: в «Вести» лежит ровно то же, что ушло в чат, — и раньше
    оговорка «полная версия в «Вестях»» отправляла игрока к обрезанному тексту.
    """
    await db.add_notification(vk_id, text)
    return await push(vk_id, text, kind=kind, keyboard=keyboard)


async def push(vk_id, text, kind="general", keyboard=None):
    """Только в чат: запись в «Вестях» уже сделал тот, кто зовёт.

    Нужна свёрнутым вестям дня (`game/digest`): они держат одну строку в «Вестях»
    и в чат отправляют её же — без второй такой же записи.
    """
    global _notification_last_sent
    # Прогон молчит: тест или разбор может взять id живого игрока (разбор доставки
    # повторяет доставку на копии базы), и весть уйдёт ему по-настоящему.
    # Флаг — `runtime.SILENT` (`MY_RPG_SILENT`), ставит его раннер тестов.
    if SILENT:
        return False
    # «Вести» игрок прочитает и без чата, а в чат мы не стучимся, пока VK
    # отвечает отказом: иначе один игрок с закрытыми сообщениями забивает лог.
    if await _is_muted(int(vk_id)):
        return False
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
        # Одно сообщение ВК — не длиннее 4096 знаков, поэтому длинное донесение
        # уезжает несколькими частями (клавиатура — с последней).
        from game import textfmt
        parts = textfmt.split_message(text)
        for i, part in enumerate(parts):
            await bot.api.messages.send(
                peer_id=int(vk_id), message=part,
                keyboard=(keyboard or "") if i == len(parts) - 1 else "",
                random_id=int(time.time() * 1000) % 2147483647)
    except Exception as exc:
        if _refusal(exc):
            until = int(time.time()) + config.NOTIFY_MUTE_HOURS * 3600
            _notify_muted[int(vk_id)] = until
            await db.set_notify_mute(int(vk_id), until, str(exc))
            log.warning("notify refused for %s: %s — не пишу до %s", vk_id, exc,
                        time.strftime("%d.%m %H:%M", time.localtime(until)))
        else:
            log.warning("notify failed for %s: %s", vk_id, exc)
    return True


def kb_battle_detail(entry_id: int = 0):
    """Кнопка «Разбор боя»: открывает полный отчёт за записью «Вестей».

    Пока разбор спрятан (`config.SHOW_FULL_REPORT`), кнопки нет вовсе: None у
    клавиатуры — это «без кнопки», так её и зовут все ветки боя. Кнопки из уже
    отправленных вестей продолжают работать: запись в летописи осталась.
    """
    if not config.SHOW_FULL_REPORT:
        return None
    kb = Keyboard().row()
    kb.add(Text("📜 Разбор боя {}".format(entry_id) if entry_id else "📜 Разбор боя"))
    return kb.get_json()


async def notify_battle(vk_id, text, entry_id=0, card=None):
    """Уведомление о бое: карточка боя, и больше ничего.

    Карточка приходит готовой от того, кто решал бой: у него на руках отчёт,
    а у карточки свой язык — исход, причина, силы, стена, строй, потери, добыча.
    Полный разбор (условия боя и распорядок ратей) спрятан: он лежит в «Вестях»,
    но игроку не показывается (`config.SHOW_FULL_REPORT`). Без карточки
    отправляем отчёт как есть: он и сам короток, а резать его по строкам больше
    не за чем.
    """
    body = card or text
    kb = kb_battle_detail(entry_id) if entry_id else None
    await notify(vk_id, body, kind="battle", keyboard=kb)


async def notify_clan_members(clan_id, text):
    for vk_id in await db.clan_member_ids(clan_id):
        await notify(vk_id, text)


async def notify_rally_participants(clan_id, text, target_kind="rally"):
    """Только те, кто в сборе: уже на месте или ещё идёт к точке.

    Общая рассылка братчине зовёт в сбор, а вступившим нужно знать, кто ещё
    зашёл, — иначе состав меняется молча. target_kind различает ратный сбор на
    город ('rally'), сбор против Архикургана ('arch_rally') и сбор у крепости
    ('campaign').
    """
    ids = set()
    if target_kind == "arch_rally":
        rally = await db.get_arch_rally(clan_id)
    elif target_kind == "campaign":
        rally = await db.get_campaign(clan_id)
    else:
        rally = await db.get_rally(clan_id)
    for c in (rally or {}).get("contributions", []):
        ids.add(int(c["vk"]))
    for m in await db.get_rally_marches(clan_id, target_kind):
        ids.add(int(m["vk_id"]))
    for vk_id in ids:
        await notify(vk_id, text)
