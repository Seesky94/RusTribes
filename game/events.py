import random

from game.buildings import storage_cap


class Event:
    def __init__(self, code: str, title: str, weight: int):
        self.code = code
        self.title = title
        self.weight = weight


EVENTS = [
    # --- Позитивные ---
    Event("find_silver", "Находка", 18),
    Event("neighbours", "Добрые соседи", 22),
    Event("herd", "Приблудное стадо", 14),
    Event("smith", "Бродячий кузнец", 10),
    Event("fair", "Ярмарка", 12),
    Event("pilgrims", "Странники", 12),
    Event("driftwood", "Речной сплав", 12),
    Event("old_tools", "Забытая кузня", 10),
    Event("hunters", "Удачная охота", 12),
    Event("caravan", "Купеческий караван", 18),
    Event("strannik", "Странник", 12),
    Event("dan", "Ватага у ворот", 12),
    # --- Отрицательные ---
    Event("hail", "Град", 14),
    Event("thieves", "Ночные воры", 12),
    Event("wolfpack", "Волки у отары", 10),
    Event("sickness", "Моровая болезнь", 8),
    # --- Филлер ---
    Event("quiet", "Тихий день", 8),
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
    """Возвращает (текст вести, изменения ресурсов dict, серебро delta, очки науки delta).

    Для «каравана» возвращается (None, {}, 0, 0) — его обрабатывает фоновый
    задачник отдельно (интерактивное разграбление конницей).
    """
    changes = {}
    silver = 0
    sp = 0
    text = ""

    if event_code == "find_silver":
        silver = random.randint(1, 2)
        text = "💠 На покосе вскрылся старый тайник: +{} серебра!".format(silver)
    elif event_code == "hail":
        lost = min(player["grain"], max(30, int(player["grain"] * 0.12)))
        if lost > 0:
            changes["grain"] = -lost
            text = "🌧 Град побил посевы: еда -{}.".format(lost)
        else:
            text = "🌧 Град прошёл стороной — амбары и так пусты."
    elif event_code == "neighbours":
        res = random.choice(["wood", "grain", "stone"])
        amount = random.randint(80, 160)
        changes[res] = amount
        names = {"wood": "дерево", "grain": "еда", "stone": "камень"}
        text = "🤝 Соседи-сябры помогли с постройкой: {} +{}.".format(names[res], amount)
    elif event_code == "herd":
        amount = random.randint(100, 180)
        changes["grain"] = amount
        text = "🐄 К городищу прибилось чужое стадо: еда +{} (мясо и молоко).".format(amount)
    elif event_code == "smith":
        if player["gold"] >= 40:
            changes["gold"] = -40
            changes["iron"] = 30
            text = "⚒ Постоял у двора бродячий кузнец: золото -40, железо +30."
        else:
            text = "⚒ Бродячий кузнец заглянул, но золота на его работу не нашлось."
    elif event_code == "fair":
        amount = random.randint(200, 400)
        changes["gold"] = amount
        text = "🎪 У стен городища встала ярмарка: золото +{}.".format(amount)
    elif event_code == "pilgrims":
        sp = random.randint(15, 30)
        text = "🧑‍🦯 Странники делились мудростью у костра: очки науки +{}.".format(sp)
    elif event_code == "driftwood":
        amount = random.randint(100, 220)
        changes["wood"] = amount
        text = "🌊 Река принесла к берегу бревна: дерево +{}.".format(amount)
    elif event_code == "old_tools":
        amount = random.randint(60, 140)
        changes["iron"] = amount
        text = "🪓 В заброшенной кузне нашлись инструменты: железо +{}.".format(amount)
    elif event_code == "hunters":
        amount = random.randint(120, 240)
        changes["grain"] = amount
        silver = random.randint(0, 1)
        text = "🏹 Охотники вернулись с богатой добычей: еда +{}.".format(amount)
    elif event_code == "thieves":
        if player["gold"] >= 100:
            lost = random.randint(80, 200)
            changes["gold"] = -lost
            text = "🌙 Ночью воры обчистили клеть: золото -{}.".format(lost)
        else:
            lost = min(player["iron"], random.randint(40, 100))
            if lost > 0:
                changes["iron"] = -lost
                text = "🌙 Ночью воры утащили железо: -{}.".format(lost)
            else:
                text = "🌙 Ночью воры шарили по дворам, но брать было нечего."
    elif event_code == "wolfpack":
        lost = min(player["grain"], random.randint(80, 180))
        if lost > 0:
            changes["grain"] = -lost
            text = "🐺 Волки порвали отару у околицы: еда -{}.".format(lost)
        else:
            text = "🐺 Волки выли у околицы, но овец не было — ушли ни с чем."
    elif event_code == "sickness":
        if player["gold"] >= 60:
            lost = random.randint(60, 120)
            changes["gold"] = -lost
            text = "🤒 Мор пробежал по городу — позвали знахаря: золото -{}.".format(lost)
        else:
            lost = min(player["grain"], random.randint(60, 140))
            if lost > 0:
                changes["grain"] = -lost
                text = "🤒 Мор пробежал по городу — лечились травами: еда -{}.".format(lost)
            else:
                text = "🤒 Мор едва коснулся города — отделались молитвами."
    elif event_code == "quiet":
        text = "🌤 День прошёл тихо: к вечеру над городищем стоял покой."
    elif event_code in ("caravan", "strannik", "dan"):
        return None, {}, 0, 0
    else:
        return None, {}, 0, 0
    return text, changes, silver, sp