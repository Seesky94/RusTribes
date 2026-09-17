import random
from dataclasses import dataclass

from game.artefacts import ARTEFACT_BY_CODE, drop_artefact
from game.buildings import city_storage_cap
from game.units import UNIT_BY_CODE, army_carry


@dataclass(frozen=True)
class KurganTier:
    tier: int
    title: str
    desc: str
    sec: int
    min_army: int
    silver: tuple
    loot_res: tuple
    loot_min: int
    loot_max: int
    loss_chance: float
    loss_max: int


TIERS = [
    KurganTier(
        1, "Мелкий курган", "Холм у дороги, что скрывает под дёрном — знает лишь земля да вороны.",
        300, 3, (0, 1), ("wood", "grain", "stone", "gold"), 60, 160,
        0.18, 1,
    ),
    KurganTier(
        2, "Старое городище", "Старожилы сказывают: город здесь был, да люди ушли, а покидать нажитое не любят.",
        600, 6, (1, 2), ("wood", "grain", "stone", "iron", "gold"), 120, 320,
        0.30, 2,
    ),
    KurganTier(
        3, "Царский курган", "Земля тут издревле золотом брезжит: иные говорят, князь там спит со своей казной — да не один.",
        900, 10, (1, 3), ("wood", "grain", "stone", "iron", "gold"), 220, 550,
        0.42, 3,
    ),
]

# Серебро в курганах падает редко (растёт с тиром).
SILVER_SMALL_CHANCES = {1: 0.05, 2: 0.10, 3: 0.15}

# Вместимость обоза — та же, что у рати в PvP: сумма грузоподъёмности всех
# воинов (`game.units.army_carry`). Отдельных «курганных» чисел больше нет.
carry_capacity = army_carry


def _pick_losses(army: dict, tier: KurganTier) -> dict:
    combat = {
        code: cnt
        for code, cnt in army.items()
        if code in ("melee", "cavalry", "ranged", "flying") and cnt > 0
    }
    losses = {}
    budget = random.randint(1, tier.loss_max)
    codes = list(combat.keys())
    random.shuffle(codes)
    for code in codes:
        take = min(combat[code], budget)
        if take > 0:
            losses[code] = take
            budget -= take
        if budget <= 0:
            break
    return losses


def resolve_expedition(tier: KurganTier, army: dict, kleti_level: int,
                       carry_mult: float = 1.0, learned=None) -> dict:
    """Бросает жребий по итогам экспедиции. Возвращает отчёт."""
    report = {
        "tier": tier.tier,
        "title": tier.title,
        "silver": 0,
        "resources": {},
        "artefact": None,
        "losses": {},
        "carry": carry_capacity(army, carry_mult),
    }

    if random.random() < SILVER_SMALL_CHANCES.get(tier.tier, 0.05):
        report["silver"] = random.randint(*tier.silver)

    # Потолок клада — амбары города со всей наукой («Житница»), а не голая
    # таблица Клетей: иначе добыча пропадала бы над 90 000, хотя амбары
    # держат 108 000.
    cap = min(report["carry"], city_storage_cap({"kleti": {"level": kleti_level}}, learned))
    room = cap
    for r in tier.loot_res:
        if room <= 0:
            break
        # Золото — гарантированная часть клада, но в пределах общего обоза.
        amount = min(random.randint(tier.loot_min, tier.loot_max), room)
        room -= amount
        report["resources"][r] = amount
    if "gold" in tier.loot_res and "gold" not in report["resources"] and report["carry"] > 0:
        report["resources"]["gold"] = 1

    report["artefact"] = drop_artefact(tier.tier)

    # Слабый отряд рискует больше: считаем только боевые рода (обоз не держит строй).
    combat = sum(v for k, v in army.items()
                 if k in ("melee", "cavalry", "ranged", "flying", "mercenary") and v > 0)
    if combat < tier.min_army * 2:
        if random.random() < tier.loss_chance + 0.15:
            report["losses"] = _pick_losses(army, tier)
    elif random.random() < tier.loss_chance:
        report["losses"] = _pick_losses(army, tier)

    return report


def format_report(report: dict, ru_names: dict | None = None) -> str:
    from game.units import RU_FALLBACK

    names = ru_names or RU_FALLBACK
    names_res = {"wood": "дерево", "grain": "еда", "stone": "камень",
                 "iron": "железо", "gold": "золото", "silver": "серебро"}
    # Зачин варьируется по результату: богатый поход, поход с потерями и пустой — каждая история своя.
    opener = f"⛏ Отряд вернулся с «{report['title']}» — добыча сдана на склад:"
    if report["losses"] and not (report["silver"] or report["resources"]):
        opener = f"⛏ Вернулись с «{report['title']}» не с пустыми руками — с голыми щитами:"
    lines = [opener]
    if report["silver"]:
        lines.append(f"  💠 Серебро: {report['silver']}")
    if report["resources"]:
        loot = ", ".join(f"{names_res[r]} +{v}" for r, v in report["resources"].items())
        lines.append(f"  📦 {loot}")
    if report.get("tithe"):
        t = ", ".join(f"{names_res.get(r, r)} ×{v}" for r, v in report["tithe"].items())
        lines.append(f"  💰 Десятина в казну братчины: {t}")
    if report.get("artefact"):
        a = ARTEFACT_BY_CODE[report["artefact"]]
        lines.append(f"  🧿 Найден «{a.title}»! ({a.desc}, навсегда)")
    if report["losses"]:
        lost = ", ".join(f"{names.get(code, code)} -{v}" for code, v in report["losses"].items())
        lines.append(f"  ⚰ Полегло в стычке с диким племенем: {lost}")
    if report.get("saved"):
        saved = ", ".join(f"{names.get(code, code)} +{v}" for code, v in report["saved"].items())
        lines.append(f"  💚 Лекари выходили раненых: {saved}")
    if not report["silver"] and not report["resources"]:
        lines.append("  В холме ни зёрнышка — видно, кто-то уж навестил его раньше...")
    return "\n".join(lines)


def recommend_expedition_army(army: dict, tier, storage: int | None = None) -> dict:
    """Состав обычного отряда: минимум бойцов + обоз под максимальную добычу тира.

    Добыча генерируется для каждого ресурса кургана, поэтому максимум равен
    len(loot_res) × loot_max. Носильщиков берём ровно столько, чтобы рать
    унесла этот максимум (с учётом вместимости амбаров, если передана).
    Несёт каждый воин (`UnitSlot.capacity`): бойцы тоже вносят свою долю,
    но основной груз везут обозники — один обозник стоит дюжины пеших.

    Без боевого войска отряд не собирается: курган разграбить некому. А если
    боевая рать есть, но носильщиков не хватает на весь клад, честно берём
    меньше бойцов? Нет — бой должен выигрываться, поэтому берём положенный
    минимум бойцов, а для кладоискания стараемся обойтись тем, что есть:
    максимум добычи в этом случае ограничен вместимостью обоза (это видно
    в карточке кургана по «Грузоподъёмность»).
    """
    min_army = getattr(tier, "min_army", 1)
    combat_total = sum(army.get(code, 0) for code in ("melee", "cavalry", "ranged", "flying", "mercenary"))
    if combat_total <= 0:
        return {}
    need = min(min_army, combat_total)
    max_loot = len(tier.loot_res) * tier.loot_max
    target = min(max_loot, storage) if storage else max_loot
    result = {}
    for code in ("melee", "cavalry", "ranged", "mercenary"):
        take = min(army.get(code, 0), max(0, need - sum(result.values())))
        if take: result[code] = take
    if sum(result.values()) < min_army:
        for code, count in army.items():
            if code != "carrier" and code not in result:
                take = min(count, min_army - sum(result.values()))
                if take: result[code] = take
    # Сколько обозников добрать, чтобы выбранные бойцы вместе с обозом
    # покрыли максимум добычи тира. Груз самих бойцов уже учтён.
    carrier_cap = UNIT_BY_CODE["carrier"].capacity
    missing = max(0, target - army_carry(result))
    carriers = min(army.get("carrier", 0), -(-missing // carrier_cap) if carrier_cap else 0)
    if carriers:
        result["carrier"] = carriers
    return result
