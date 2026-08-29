from dataclasses import dataclass


@dataclass(frozen=True)
class Artefact:
    code: str
    title: str
    desc: str
    prod_bonus: float = 0.0
    attack_bonus: float = 0.0
    defense_bonus: float = 0.0
    carry_bonus: float = 0.0
    max_useful: int = 20


ARTEFACTS = [
    Artefact("obereg_rod", "Оберег рода", "+2% ко всей добыче за штуку",
             prod_bonus=0.02),
    Artefact("obereg_okhoty", "Оберег охотника", "+10% вместимости обоза за штуку",
             carry_bonus=0.10),
    Artefact("mech_askolda", "Меч Аскольда", "+4% к атаке войска за штуку",
             attack_bonus=0.04),
    Artefact("kolchuga_ratibora", "Кольчуга Ратибора", "+4% к обороне за штуку",
             defense_bonus=0.04),
]

ARTEFACT_BY_CODE = {a.code: a for a in ARTEFACTS}


def drop_artefact(tier: int) -> str | None:
    """Жребий находки для кургана тира 1-3."""
    import random

    if random.random() > (0.12, 0.22, 0.35)[tier - 1]:
        return None
    pool = ["obereg_rod"] * 3 + ["obereg_okhoty"] * 2 + ["mech_askolda"] * 2 + ["kolchuga_ratibora"] * 2
    if tier >= 2:
        pool += ["mech_askolda", "kolchuga_ratibora"]
    return random.choice(pool)


def artefact_bonuses(artefacts: dict) -> dict:
    out = {"prod": 1.0, "attack": 1.0, "defense": 1.0, "carry": 1.0}
    for code, count in artefacts.items():
        a = ARTEFACT_BY_CODE.get(code)
        if a is None or count <= 0:
            continue
        count = min(count, a.max_useful)
        out["prod"] += a.prod_bonus * count
        out["attack"] += a.attack_bonus * count
        out["defense"] += a.defense_bonus * count
        out["carry"] += a.carry_bonus * count
    return out
