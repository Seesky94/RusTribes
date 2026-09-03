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

# Лот рынка висит не дольше 48 часов, после чего снимается с продажи.
MARKET_ORDER_TTL_SEC = 48 * 3600

def sell_gain(res: str, amount: int) -> int:
    rate = SELL_RATES.get(res)
    if rate is None:
        return -1
    return int(amount * rate)


def market_max_price(resource: str) -> int:
    """Потолок цены лота: справочная цена × MARKET_MAX_PRICE_MULT.

    Игроки сами двигают экономику рынка, но абсурдных цен не будет.
    """
    import config
    return int(config.MARKET_PRICES.get(resource, 100) * config.MARKET_MAX_PRICE_MULT)


def army_value(army: dict) -> int:
    return sum(
        sum(UNIT_BY_CODE[code].cost.values()) * cnt
        for code, cnt in army.items()
        if code in UNIT_BY_CODE
    )
