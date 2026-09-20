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


def time_left(until: int) -> str:
    left = until - int(time.time())
    if left <= 0:
        return "истёк"
    h = int(left // 3600)
    m = int((left % 3600) // 60)
    return f"{h} ч {m} мин" if h else f"{m} мин"
