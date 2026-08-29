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
    description: str


MARCH_TYPES = {
    "attack": MarchType("attack", "Поход", 0.20, 1.0, "Обычная атака города."),
    "raid": MarchType("raid", "Налёт", 0.30, 0.85, "Больше добычи, но слабее удар."),
    "siege": MarchType("siege", "Осада", 0.10, 1.15, "Сильный удар, но почти без добычи."),
    "rob": MarchType("rob", "Грабёж", config.ROB_LOOT_SHARE, config.ROB_ATTACK_MULT, f"До половины казни жертвы за раз, не более {config.ROB_MAX_PER_DAY} грабежей в день."),
    "slaves": MarchType("slaves", "Захват рабов", 0.05, 0.95, "До трети населения уводится в полон — на торгу даёт золото."),
    "demolish": MarchType("demolish", "Разрушение", 0.05, 1.10, "Прорвавшиеся воины ломают здания, снижая их уровень."),
    "estate_capture": MarchType("estate_capture", "Захват владения", 0.0, 1.0, "Окрас внешнего владения."),
}


def march_type(code: str) -> MarchType:
    return MARCH_TYPES.get(code, MARCH_TYPES["attack"])


def demolition_count(breach_share: float) -> int:
    """Сколько зданий ломает прорыв: каждые 20% прорвавшихся — 1 здание (1–5).

    20% прошедших — 1 здание, 60%+ — 3, 100% — 5.
    """
    return max(1, min(5, int(breach_share / 0.2 + 1e-9)))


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
