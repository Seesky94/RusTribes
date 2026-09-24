"""Чины братчины: кто что ведёт.

У участника два разных признака. **Уровень** — глава, старшина, дружинник:
он про порядок в братчине (приглашения, заявки, исключение). **Чин** — воевода,
казначей, разведчик, дипломат: он про дело, и чин держит один человек.

Право считается одним правилом:

* глава может всё;
* чин открывает своему держателю ровно своё дело;
* **пока чин не назначен, дело ведут глава и старшины** — так малая братчина
  из трёх человек работает, как работала, а назначение чина передаёт дело
  конкретному человеку, а не оставляет его «у всех».

Поэтому здесь же живут и проверки порядка (`can_manage_order`): раньше строка
`role in ("leader", "officer")` была разбросана по экранам, и добавить пятое
исключение можно было, только найдя все места.
"""

# code → как чин зовётся в игре
POSTS = {
    "voivode": "воевода",
    "treasurer": "казначей",
    "scout": "разведчик",
    "envoy": "дипломат",
}

# дело → (код чина, что это значит для игрока)
DUTIES = {
    "marches": ("voivode", "сборы и общий поход из крепости"),
    "treasury": ("treasurer", "казна, исследование и стройка крепости"),
    "watch": ("scout", "дозор братчины: чужие рати"),
    "diplomacy": ("envoy", "союз, война и мир"),
}

# Дела, которые ведут глава и старшины, пока чин не назначен. Дипломатии
# тут нет намеренно: союз и война — решение за всю братчину, и без дипломата
# их ведает только глава (так было и до чинов).
OFFICER_FALLBACK = ("marches", "treasury", "watch")

# Слова, которыми чин пишут в команде: «братчина чин 123 воевода».
_POST_WORDS = {
    "воевода": "voivode", "воеводу": "voivode", "воеводе": "voivode",
    "воевода.": "voivode",
    "казначей": "treasurer", "казначея": "treasurer", "казначею": "treasurer",
    "разведчик": "scout", "разведчика": "scout", "разведчику": "scout",
    "дипломат": "envoy", "дипломата": "envoy", "дипломату": "envoy",
}


def role_of(clan) -> str:
    """Уровень участника: глава, старшина или дружинник."""
    if clan is None:
        return ""
    try:
        return clan["member_role"] if "member_role" in clan.keys() else ""
    except (KeyError, IndexError, TypeError):
        return ""


def post_of(clan) -> str:
    """Чин участника или пустая строка."""
    if clan is None:
        return ""
    try:
        return clan["member_post"] if "member_post" in clan.keys() else ""
    except (KeyError, IndexError, TypeError):
        return ""


def _holder_vk(clan, post: str):
    """vk_id того, кто держит чин, или None."""
    if clan is None:
        return None
    try:
        return clan["post_" + post] if ("post_" + post) in clan.keys() else None
    except (KeyError, IndexError, TypeError):
        return None


def parse_post(text: str):
    """Чин из слова игрока. None — не разобрали."""
    word = (text or "").strip().lower().rstrip("!.,")
    return _POST_WORDS.get(word)


def can_manage_order(clan) -> bool:
    """Порядок в братчине: приглашения, заявки, исключение."""
    return role_of(clan) in ("leader", "officer")


def can_appoint(clan) -> bool:
    """Роли и чины раздаёт только глава."""
    return role_of(clan) == "leader"


def can_found_keep(clan) -> bool:
    """Крепость ставит глава: он даёт имя и клетку."""
    return role_of(clan) == "leader"


def may(clan, duty: str) -> bool:
    """Вправе ли этот участник вести дело братчины."""
    code, _ = DUTIES[duty]
    role = role_of(clan)
    if not role:
        return False
    if role == "leader":
        return True
    if post_of(clan) == code:
        return True
    # Чин свободен — дело на главе и старшинах, как было до чинов.
    return (role == "officer" and duty in OFFICER_FALLBACK
            and _holder_vk(clan, code) is None)


def deny_text(duty: str) -> str:
    """Отказ: одно и то же объяснение на всех экранах."""
    if duty == "diplomacy":
        return "Союз, войну и мир ведёт глава или дипломат."
    _, what = DUTIES[duty]
    return "Это дело братчины: {} ведёт чин, а чин раздаёт глава.".format(what)


def watch_vk(clan):
    """Кому идёт весть дозора братчины.

    Дело разведчика — вести о чужой рати (её читает `game/meet.py`), но у
    вести должен быть один адресат: держащий чин, а без чина — глава.
    """
    if clan is None:
        return 0
    scout = _holder_vk(clan, "scout")
    if scout:
        return int(scout)
    try:
        return int(clan["leader_vk_id"] or 0)
    except (KeyError, IndexError, TypeError):
        return 0


def post_lines(holders: dict) -> list:
    """Строки о чинах для экранов: что за дело и кто его ведёт сейчас."""
    lines = []
    for code, title in POSTS.items():
        what = next(what for post, what in DUTIES.values() if post == code)
        who = holders.get(code) or "пусто"
        lines.append("   • {} — {} · {}".format(title, who, what))
    return lines
