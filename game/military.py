from dataclasses import dataclass
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import config


@dataclass(frozen=True)
class MarchType:
    code: str
    title: str
    loot_share: float
    attack_multiplier: float
    # Осадный снаряд (обоз и таран Осадной гильдии) катится с тем походом,
    # что идёт брать город: у «Похода» он свой, у коротких набегов — нет.
    siege_train: bool = False


MARCH_TYPES = {
    "attack": MarchType("attack", "Поход", 0.20, 1.0, siege_train=True),
    "raid": MarchType("raid", "Налёт", 0.30, 0.85),
    "rob": MarchType("rob", "Грабёж", config.ROB_LOOT_SHARE, config.ROB_ATTACK_MULT),
    "slaves": MarchType("slaves", "Захват рабов", 0.05, 0.95),
    "estate_capture": MarchType("estate_capture", "Захват владения", 0.0, 1.0),
    "rally": MarchType("rally", "Ратный сбор", 0.0, 1.0, siege_train=True),
}


def march_type(code: str) -> MarchType:
    return MARCH_TYPES.get(code, MARCH_TYPES["attack"])


def can_attack(created_at: str | None, now: int, min_age_hours: int = 2) -> bool:
    """Защита новичков: до указанного возраста игрок не может атаковать."""
    if not created_at:
        return False
    from datetime import datetime, timezone
    try:
        created = datetime.strptime(created_at, "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
    except ValueError:
        return False
    return now - int(created.timestamp()) >= min_age_hours * 3600
