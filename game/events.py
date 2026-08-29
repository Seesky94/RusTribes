import random

from game.buildings import storage_cap


class Event:
    def __init__(self, code: str, title: str, weight: int):
        self.code = code
        self.title = title
        self.weight = weight


EVENTS = [
    Event("find_silver", "Находка", 20),
    Event("hail", "Град", 15),
    Event("neighbours", "Добрые соседи", 25),
    Event("herd", "Приблудное стадо", 15),
    Event("smith", "Бродячий кузнец", 10),
    Event("quiet", "Тихий день", 15),
]

_EVENT_BY_CODE = {e.code: e for e in EVENTS}


def pick_event() -> Event:
    total = sum(e.weight for e in EVENTS)
    t = random.randint(1, total)
    acc = 0
    for e in EVENTS:
        acc += e.weight
        if t <= acc:
            return e
    return EVENTS[-1]


def apply_event(event_code: str, player, kleti_level: int) -> tuple:
    """Возвращает (текст вести, изменения ресурсов dict, серебро delta)."""
    vk_id = player["vk_id"]
    cap = storage_cap(kleti_level)
    changes = {}
    silver = 0
    text = ""

    if event_code == "find_silver":
        silver = random.randint(1, 2)
        text = f"💠 На покосе вскрылся старый тайник: +{silver} серебра!"
    elif event_code == "hail":
        lost = min(player["grain"], max(30, int(player["grain"] * 0.12)))
        if lost > 0:
            changes["grain"] = -lost
            text = f"🌧 Град побил посевы: еда -{lost}."
        else:
            text = "🌧 Град прошёл стороной — амбары и так пусты."
    elif event_code == "neighbours":
        res = random.choice(["wood", "grain", "stone"])
        amount = random.randint(80, 160)
        changes[res] = amount
        names = {"wood": "дерево", "grain": "еда", "stone": "камень"}
        text = f"🤝 Соседи-сябры помогли с постройкой: {names[res]} +{amount}."
    elif event_code == "herd":
        amount = random.randint(100, 180)
        changes["grain"] = amount
        text = f"🐄 К городищу прибилось чужое стадо: еда +{amount} (мясо и молоко)."
    elif event_code == "smith":
        if player["gold"] >= 40:
            changes["gold"] = -40
            changes["iron"] = 30
            text = "⚒ Постоял у двора бродячий кузнец: золото -40, железо +30."
        else:
            text = "⚒ Бродячий кузнец заглянул, но золота на его работу не нашлось."
    else:
        return None, {}, 0
    return text, changes, silver
