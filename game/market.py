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

def sell_gain(res: str, amount: int, learned=None) -> int:
    """Сколько золота даёт бросовый сбыт на торге.

    «Гостиный двор» забирает назад долю потери (`SELL_LOSS_REFUND`): торговец
    с этой наукой теряет на сбыте меньше, но полной цены торг не даёт — она
    живёт на рынке игроков.
    """
    from game.sciences import sell_loss_refund

    rate = SELL_RATES.get(res)
    if rate is None:
        return -1
    refund = sell_loss_refund(set(learned or ()))
    if refund:
        rate = rate + (1.0 - rate) * refund
    return int(amount * rate)


def market_max_price(resource: str) -> int:
    """Потолок цены лота: справочная цена × MARKET_MAX_PRICE_MULT.

    Игроки сами двигают экономику рынка, но абсурдных цен не будет.
    """
    import config
    return int(config.MARKET_PRICES.get(resource, 100) * config.MARKET_MAX_PRICE_MULT)
