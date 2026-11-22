import random

import config


class Event:
    def __init__(self, code: str, title: str, weight: int):
        self.code = code
        self.title = title
        self.weight = weight


EVENTS = [
    # --- Позитивные ---
    Event("hoard", "Старый тайник", 20),
    Event("neighbours", "Добрые соседи", 24),
    Event("herd", "Приблудное стадо", 14),
    Event("smith", "Бродячий кузнец", 10),
    Event("fair", "Ярмарка", 14),
    Event("pilgrims", "Странники", 12),
    Event("driftwood", "Речной сплав", 12),
    Event("old_tools", "Забытая кузня", 10),
    Event("hunters", "Удачная охота", 14),
    Event("caravan", "Купеческий караван", 20),
    # --- Отрицательные ---
    Event("hail", "Град", 12),
    Event("thieves", "Ночные воры", 10),
    Event("wolfpack", "Волки у отары", 8),
    Event("sickness", "Моровая болезнь", 8),
]

def pick_event() -> Event:
    total = sum(e.weight for e in EVENTS)
    t = random.randint(1, total)
    acc = 0
    for e in EVENTS:
        acc += e.weight
        if t <= acc:
            return e
    return EVENTS[-1]


def caravan_offer(scale: int = 1) -> tuple:
    """Купеческий караван у ворот: (охрана, добыча).

    Числа живут в config: охрана и обоз растут вместе с Городищем, поэтому
    топ не получает тот же караван, что и новичок. Считается здесь, а не в
    задачнике, чтобы налёт и весть о нём брали одни и те же числа.
    """
    scale = max(1, int(scale))
    guards = random.randint(*config.CARAVAN_GUARDS) * scale
    loot = {"gold": random.randint(*config.CARAVAN_GOLD) * scale,
            random.choice(["wood", "grain", "stone", "iron"]):
                random.randint(*config.CARAVAN_RES) * scale}
    return guards, loot


def apply_event(event_code: str, player, kleti_level: int, scale: int = 1) -> tuple:
    """Возвращает (текст вести, изменения ресурсов dict, серебро delta, очки науки delta).

    scale (1–5) — уровень развития игрока (уровень Городища): находки растут
    вместе с экономикой, потери считаются процентами от текущих запасов,
    чтобы не бить по новичкам и быть ощутимыми для топов.

    Для «каравана» возвращается (None, {}, 0, 0) — его обрабатывает фоновый
    задачник отдельно (интерактивное разграбление конницей).
    """
    changes = {}
    silver = 0
    sp = 0
    text = ""
    scale = max(1, int(scale))

    if event_code == "hoard":
        # Серебро — валюта варниц, в тайниках его нет: старая заначка княжьих
        # времён отдаёт золотом и железом.
        gold = random.randint(60, 140) * scale
        iron = random.randint(20, 50) * scale
        changes["gold"] = gold
        changes["iron"] = iron
        text = "🏺 На покосе вскрылся старый тайник. Золото +{}, железо +{}.".format(gold, iron)
    elif event_code == "hail":
        lost = min(player["grain"], max(60, int(player["grain"] * 0.05)))
        if lost > 0:
            changes["grain"] = -lost
            text = "🌧 Град лёг на поля. Еда -{}.".format(lost)
        else:
            text = "🌧 Град прошёл стороной."
    elif event_code == "neighbours":
        res = random.choice(["wood", "grain", "stone"])
        amount = random.randint(80, 160) * scale
        changes[res] = amount
        names = {"wood": "дерево", "grain": "еда", "stone": "камень"}
        text = "🤝 Соседнее племя прислало дары. {} +{}.".format(names[res], amount)
    elif event_code == "herd":
        amount = random.randint(100, 180) * scale
        changes["grain"] = amount
        text = "🐄 Чужое стадо прибилось к городищу. Еда +{}.".format(amount)
    elif event_code == "smith":
        if player["gold"] >= 40 * scale:
            changes["gold"] = -40 * scale
            changes["iron"] = 30 * scale
            text = "⚒ Бродячий кузнец взялся за работу. Золото -{}, железо +{}.".format(40 * scale, 30 * scale)
        else:
            text = "⚒ Бродячий кузнец не нашёл работы."
    elif event_code == "fair":
        amount = random.randint(200, 400) * scale
        changes["gold"] = amount
        text = "🎪 Под стенами встала ярмарка. Золото +{}.".format(amount)
    elif event_code == "pilgrims":
        # Наука — ресурс долгого изучения: даже у топа событие даёт скромно
        # и НЕ растёт с уровнем Городища (иначе топ получает месяцы науки за раз).
        sp = random.randint(4, 10)
        text = "🚶 Странники у костра рассказали о дальних землях. Науки +{}.".format(sp)
    elif event_code == "driftwood":
        amount = random.randint(100, 220) * scale
        changes["wood"] = amount
        text = "🌊 Река выбросила на берег брёвна. Дерево +{}.".format(amount)
    elif event_code == "old_tools":
        amount = random.randint(60, 140) * scale
        changes["iron"] = amount
        text = "🪓 В заброшенной кузне нашлись инструменты. Железо +{}.".format(amount)
    elif event_code == "hunters":
        amount = random.randint(120, 240) * scale
        changes["grain"] = amount
        text = "🏹 Охотники вернулись с добычей. Еда +{}.".format(amount)
    elif event_code == "thieves":
        if player["gold"] >= 500:
            lost = max(60, int(player["gold"] * random.uniform(0.02, 0.05)))
            changes["gold"] = -lost
            text = "🌙 Ночью воры обчистили клеть. Золото -{}.".format(lost)
        else:
            lost = min(player["iron"], max(40, int(player["iron"] * random.uniform(0.02, 0.04))))
            if lost > 0:
                changes["iron"] = -lost
                text = "🌙 Ночью воры обчистили двор. Железо -{}.".format(lost)
            else:
                text = "🌙 Ночью воры ушли ни с чем."
    elif event_code == "wolfpack":
        lost = min(player["grain"], max(60, int(player["grain"] * random.uniform(0.01, 0.03))))
        if lost > 0:
            changes["grain"] = -lost
            text = "🐺 Волки порвали отару за околицей. Еда -{}.".format(lost)
        else:
            text = "🐺 Волки выли у околицы."
    elif event_code == "sickness":
        if player["gold"] >= 500:
            lost = max(60, int(player["gold"] * random.uniform(0.015, 0.03)))
            changes["gold"] = -lost
            text = "🤒 Мор прошёл по городу. Золото -{}.".format(lost)
        else:
            lost = min(player["grain"], max(60, int(player["grain"] * random.uniform(0.01, 0.02))))
            if lost > 0:
                changes["grain"] = -lost
                text = "🤒 Мор прошёл по городу. Еда -{}.".format(lost)
            else:
                text = "🤒 Мор прошёл стороной."
    elif event_code == "caravan":
        return None, {}, 0, 0
    else:
        return None, {}, 0, 0
    return text, changes, silver, sp