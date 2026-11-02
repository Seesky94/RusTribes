from dataclasses import dataclass
from datetime import datetime, timezone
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
    # Общий поход братчины — два этапа одного дела (game/campaign): рати идут к
    # крепости, а по сроку дружина выходит оттуда к цели. Осадный снаряд на этих
    # маршах не разворачивают: обоз и таран катятся с боем у цели — его ведёт
    # ратный сбор, в который дружина сходится (game.resolve.resolve_rally).
    "campaign": MarchType("campaign", "Сбор у крепости", 0.0, 1.0),
    "campaign_out": MarchType("campaign_out", "Общий поход", 0.0, 1.0),
    # Одиночный штурм Архикургана: у орды нет ни стен, ни казны, поэтому ни
    # добычи сверх обычной, ни осадного снаряда этот поход не даёт.
    "arch_attack": MarchType("arch_attack", "Штурм Архикургана", 0.0, 1.0),
    # События на карте: короткие вылазки к деревне, засаде, капищу или залежи.
    "site_raid": MarchType("site_raid", "Набег на деревню", 0.0, 1.0),
    "site_clear": MarchType("site_clear", "Обезвредить засаду", 0.0, 1.0),
    "site_science": MarchType("site_science", "За знанием", 0.0, 1.0),
    "site_gold": MarchType("site_gold", "За золотом", 0.0, 1.0),
    "site_mine": MarchType("site_mine", "Добыча залежи", 0.0, 1.0),
    # Обратный путь обоза: караван сдал груз и вернулся домой тем же путём,
    # что и уходил (game/caravan). Не бой — ни добычи, ни тарана.
    "caravan_return": MarchType("caravan_return", "Возврат обоза", 0.0, 1.0),
}


def march_type(code: str) -> MarchType:
    return MARCH_TYPES.get(code, MARCH_TYPES["attack"])


def city_age_seconds(created_at: str | None, now: int) -> int | None:
    """Возраст города в секундах; None, если дата не читается."""
    if not created_at:
        return None
    try:
        created = datetime.strptime(created_at, "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
    except (ValueError, TypeError):
        return None
    return max(0, int(now) - int(created.timestamp()))


def protection_left(created_at: str | None, now: int, hours: int | None = None) -> int:
    """Сколько секунд ещё держится щит молодого города.

    Щит считается по возрасту **цели**, а не нападающего: новый город нельзя
    штурмовать, грабить, брать за полоном и в налёт, пока ему не исполнится
    `NEWBIE_PROTECTION_HOURS`. Подмога и разведка под щит не попадают — они
    не отнимают у города ничего.
    """
    limit = int(config.NEWBIE_PROTECTION_HOURS if hours is None else hours)
    age = city_age_seconds(created_at, now)
    if age is None:
        return 0
    return max(0, limit * 3600 - age)


def can_attack(created_at: str | None, now: int, min_age_hours: int = 2) -> bool:
    """Достиг ли город возраста, с которого его можно атаковать."""
    age = city_age_seconds(created_at, now)
    if age is None:
        return False
    return age >= min_age_hours * 3600
