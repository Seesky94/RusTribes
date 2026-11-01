import time
from dataclasses import dataclass

import db


@dataclass(frozen=True)
class Scroll:
    code: str
    title: str
    desc: str
    cost: int
    hours: int


# Цены — в серебре, и они высоки намеренно: серебро в мире идёт только с варниц,
# и свиток должен быть решением ("под поход" или "под разведку"), а не вечным фоном.
# Раньше урожай и быстрые ноги стоили 3 при доходе варницы до 8.6 в час — баф
# держали круглосуточно и ещё оставалось. Цены выросли вчетверо-впятеро.
SCROLLS = [
    Scroll("harvest", "Свиток урожая", "+30% ко всей добыче", 15, 24),
    Scroll("shield", "Оберег мира", "разбойники обходят город стороной", 20, 48),
    Scroll("swift_feet", "Свиток быстрых ног", "марши и разведка на 40% быстрее", 12, 24),
]

SCROLL_BY_CODE = {s.code: s for s in SCROLLS}

# Свиток можно брать впрок: каждый купленный срок ложится к действующему, пока
# запас не дошёл до недели. Дальше — «больше не берут»: держать усиление дольше
# не даём, иначе один игрок живёт в бафах круглыми сутками.
MAX_STOCK_HOURS = 7 * 24


def stock_room(until, hours, now=None) -> int:
    """Сколько ещё сроков этого свитка влезет в запас впрок.

    Считаем целыми сроками, а не «сколько часов осталось до потолка»: свиток
    кладётся целиком, поэтому 48-часовой упирается в шесть суток, а не в семь.
    Лавка должна обещать ровно то, что покупка исполнит.
    """
    now = int(now if now is not None else time.time())
    step = max(1, int(hours)) * 3600
    left = max(0, int(until or 0) - now)
    return max(0, (MAX_STOCK_HOURS * 3600 - left) // step)


def stock_text(until, hours, now=None) -> str:
    """Что лавка говорит о запасе впрок: «ещё 4 д. 0 ч» или «больше не берут»."""
    room = stock_room(until, hours, now)
    if room <= 0:
        return "больше не берут"
    return "ещё {}".format(_span_text(room * max(1, int(hours)) * 3600))


# Сток серебра: ускорение работ. Час работы — один знак, округляя вверх
# и не меньше одного: спешка стоит, даже если осталось десять минут.
SPEEDUP_SILVER_PER_HOUR = 1


def speedup_cost(seconds_left: int) -> int:
    """Сколько серебра стоит достроить стройку или дождаться найма сейчас."""
    hours = (max(0, int(seconds_left)) + 3599) // 3600
    return max(1, hours * SPEEDUP_SILVER_PER_HOUR)


async def is_active(vk_id: int, code: str) -> bool:
    until = await db.get_buff_until(vk_id, code)
    return until is not None and until > int(time.time())


async def speed_mult(vk_id: int) -> float:
    return 0.6 if await is_active(vk_id, "swift_feet") else 1.0


async def harvest_mult(vk_id: int) -> float:
    return 1.30 if await is_active(vk_id, "harvest") else 1.0


def _span_text(seconds: int) -> str:
    h = int(seconds) // 3600
    m = (int(seconds) % 3600) // 60
    if h >= 48:
        # Длинный запас читается днями: «4 д. 6 ч» понятнее, чем «102 ч 10 мин».
        days, rest = divmod(h, 24)
        return "{} д. {}".format(days, "{} ч".format(rest)) if rest else "{} д.".format(days)
    if not h:
        return "{} мин".format(m)
    # Ровный час не носит за собой «0 мин»: «6 ч» — это срок, «6 ч 0 мин» — выгрузка.
    return "{} ч {}".format(h, "{} мин".format(m)) if m else "{} ч".format(h)


def time_left(until: int) -> str:
    left = int(until) - int(time.time())
    if left <= 0:
        return "истёк"
    return _span_text(left)
