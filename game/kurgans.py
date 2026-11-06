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
    loot_res: tuple
    loot_min: int
    loot_max: int
    loss_chance: float
    loss_max: int


TIERS = [
    KurganTier(
        1, "Мелкий курган", "Холм у дороги: что скрыто под дёрном, знают лишь земля да вороны.",
        300, 3, ("wood", "grain", "stone", "gold"), 60, 160,
        0.18, 1,
    ),
    KurganTier(
        2, "Старое городище", "Старожилы сказывают: город здесь был, да люди ушли, а покидать нажитое не любят.",
        600, 6, ("wood", "grain", "stone", "iron", "gold"), 120, 320,
        0.30, 2,
    ),
    KurganTier(
        3, "Царский курган", "Земля тут издревле золотом брезжит: иные говорят, князь там спит со своей казной — да не один.",
        900, 10, ("wood", "grain", "stone", "iron", "gold"), 220, 550,
        0.42, 3,
    ),
]

# Серебро — валюта варниц, а не курганов: в холме его почти нет (шанс 2%,
# и то одна монета). Раньше с третьего тира падало до трёх и с шансом 15%,
# и серебро лилось из всех PvE-дыр — за варницы тогда никто не дрался.
SILVER_SMALL_CHANCE = 0.02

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
        "carry": carry_capacity(army, carry_mult, learned),
    }

    if random.random() < SILVER_SMALL_CHANCE:
        report["silver"] = random.randint(0, 1)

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


def format_report(report: dict, ru_names: dict | None = None, brief: bool = False) -> str:
    """Весть об экспедиции — тем же языком, что карточка боя.

    Перечни (добыча, потери, вышедшие лекарями) идут столбиком, рода зовутся
    как в игре («пехота», «ловчие птицы»), а минус — один и без пробела:
    «пехота −1», а не «Пехота - 1» в строку через запятую. В строку все это
    уезжало вправо и на телефоне переносилось не там, где надо.

    brief=True — короткая весть для уведомления: исход, добыча и потери.
    Описание находки и вышедших лекарями оставляем полному отчёту — он ложится
    в «Вести», и оттуда его читают целиком; в уведомлении они не решают ничего
    (что даёт находка, видно на экране «Бонусы»).
    """
    from game.battle_report import losses_total
    from game.textfmt import bullets, headed
    from game.units import RU_FALLBACK

    names = ru_names or RU_FALLBACK
    names_res = {"wood": "дерево", "grain": "еда", "stone": "камень",
                 "iron": "железо", "gold": "золото", "silver": "серебро"}
    losses = report["losses"] or {}
    haul = [f"{names_res.get(r, r)} +{v}" for r, v in report["resources"].items()]
    if report["silver"]:
        haul.append(f"серебро +{report['silver']}")
    # Зачин — заголовок вести: добыча сдана, вернулись ни с чем или ушли
    # с голыми щитами (когда добыча была, а унести её не смогли).
    title = report["title"]
    if haul:
        lines = [f"⛏ Отряд вернулся с «{title}» — добыча сдана на склад:"]
        lines += bullets(haul).splitlines()
        # Амбары могли не принять всё — говорим об этом здесь же, а не в журнале.
        from game.messaging import overflow_line
        over = overflow_line(report.get("overflow") or {})
        if over:
            lines.append("  " + over)
    elif losses:
        lines = [f"⛏ Вернулись с «{title}» с голыми щитами:"]
    else:
        lines = [f"⛏ Отряд вернулся с «{title}» ни с чем:"]
    if report.get("tithe"):
        lines += headed("💰 Десятина в казну братчины:",
                        [f"{names_res.get(r, r)} ×{v}" for r, v in report["tithe"].items()]
                        ).splitlines()
    if report.get("artefact"):
        a = ARTEFACT_BY_CODE[report["artefact"]]
        lines.append(f"🧿 Найдена находка: «{a.title}»" if brief
                     else f"🧿 Найдена находка: «{a.title}» — {a.desc}")
    if report.get("saved") and not brief:
        lines.append("⚔ Выбыло из строя: {}".format(
            losses_total(losses, report["saved"])))
    if losses:
        lines += headed("⚔ Потери:",
                        [f"{names.get(c, c)} −{n}" for c, n in losses.items()]).splitlines()
    if report.get("saved") and not brief:
        lines += headed("💚 Лекари вернули в строй:",
                        [f"{names.get(c, c)} +{n}" for c, n in report["saved"].items()]
                        ).splitlines()
    if not haul and not losses:
        # Добыча в холме есть всегда — её не принесли, только если нести было
        # некому: у отряда одни наёмники, а они несут ноль.
        lines.append("  🧺 Клад в холме был, да нести его некому.")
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
