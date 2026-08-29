from game.units import UNIT_BY_CODE

RESOURCE_NAMES = {
    "wood": "дерево",
    "grain": "еда",
    "stone": "камень",
    "iron": "железо",
    "gold": "золото",
    "silver": "серебро",
}

SELL_RATES = {
    "wood": 0.4,
    "grain": 0.5,
    "stone": 0.7,
    "iron": 1.1,
}

BUY_PRICES = {
    "wood": 2.0,
    "grain": 1.8,
    "stone": 3.0,
    "iron": 4.5,
}


def sell_gain(res: str, amount: int) -> int:
    rate = SELL_RATES.get(res)
    if rate is None:
        return -1
    return int(amount * rate)


def buy_cost(res: str, amount: int) -> int:
    price = BUY_PRICES.get(res)
    if price is None:
        return -1
    import math

    return math.ceil(amount * price)


def army_value(army: dict) -> int:
    return sum(
        sum(UNIT_BY_CODE[code].cost.values()) * cnt
        for code, cnt in army.items()
        if code in UNIT_BY_CODE
    )
