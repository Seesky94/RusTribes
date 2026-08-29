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


SCROLLS = [
    Scroll("harvest", "Свиток урожая", "+30% ко всей добыче", 3, 24),
    Scroll("shield", "Оберег мира", "разбойники обходят город стороной", 4, 48),
    Scroll("swift_feet", "Свиток быстрых ног", "марши и разведка на 40% быстрее", 3, 24),
]

SCROLL_BY_CODE = {s.code: s for s in SCROLLS}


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
