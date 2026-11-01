"""🏛 Личный «Учёный двор»: временные указы за очки науки.

У очков науки был один сток — исследования, и он конечен: 29 наук стоят
4500 очков, развитый город отдаёт 21 очко в час, вся лестница проходится за
девять суток (`docs/CLAN_SCIENCE_IDEA.md`, замер 20.09). Дальше очкам некуда
течь: на живой базе у двоих лежали 4591 и 3769 мёртвых очков, по миру — 29 144.

Учёный двор — второй сток: указ держится несколько часов и стоит очков науки.
Список указов и их эффекты живут здесь, потому что общая наука братчины будет
держать **те же указы** на весь состав (`docs/CLAN_SCIENCE_IDEA.md`), и второй
список в экране братчины разошёлся бы с первым.

Правила:
* разом держится не больше одного указа — иначе шесть указов стали бы вечным
  фоном и очки уходили бы не в решение, а в подписку;
* тот же указ можно взять впрок: срок ложится к действующему, пока запас не
  дошёл до `DECREE_MAX_HOURS` (сутки);
* очки уходят насовсем — обратно их не меняют.

Срок и запас считаются по тем же правилам, что у свитков (`game/scrolls.py`):
`db.buy_decree` — одна заявка под `BEGIN IMMEDIATE`.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class Decree:
    code: str
    title: str
    desc: str
    sp: int
    hours: int
    aliases: tuple = ()


# Цены — в очках науки. Развитый город собирает 21 очко в час, новичок с
# Капищем 1 уровня — 5.6: указ на шесть часов стоит дороже часа сбора у
# развитого и дешевле полного дня у новичка, поэтому указ — решение, а не фон.
DECREES = [
    Decree("goncy", "Гонцы",
           "Скачут день и ночь: рать и разведка идут на пятую часть быстрее", 25, 6,
           ("гонцы", "гонцов", "гонца")),
    Decree("stroyka", "Указ о стройке",
           "Плотники и каменщики кладут на четверть быстрее", 35, 12,
           ("стройка", "стройке", "стройку", "указ стройка")),
    Decree("zaseka", "Засека",
           "На подступах валят лес: в осаде оборона +20%", 35, 6,
           ("засека", "засеку")),
    Decree("ratnyy_ustav", "Ратный устав",
           "Читают перед строем: в походе рать бьёт на 15% сильнее", 45, 6,
           ("ратный", "ратном", "ратную", "устав")),
    Decree("skrytyy_hod", "Скрытый ход",
           "Тайная тропа из города: чужие лазутчики докладывают о тебе грубее", 30, 12,
           ("скрытый", "скрытом", "ход", "ходе")),
    Decree("chistyy_obrok", "Чистый оброк",
           "Оброк собирают без недоимок: с добычи и оброка на 15% больше", 50, 12,
           ("чистый", "чистом", "оброк", "оброке")),
]

DECREE_BY_CODE = {d.code: d for d in DECREES}

# Указы живут в той же таблице `buffs`, что и свитки, но со своим префиксом:
# так вторая механика не путает чужой код со своим.
DECREE_PREFIX = "decree:"

# Сколько срока можно держать впрок одним указом. Сутки — как раз столько,
# сколько имеет смысл решать наперёд; дальше указ стал бы подпиской.
DECREE_MAX_HOURS = 24

# Эффекты. Множители скорости — то, во что превращается время: 0.8 значит
# «на пятую часть быстрее», а не «минус 0.8».
MARCH_SPEED = 0.8
BUILD_SPEED = 0.75
DEFENSE_BONUS = 0.2
ATTACK_BONUS = 0.15
PROD_BONUS = 0.15
# «Скрытый ход» добавляет к разбросу чужого доклада: мера та же, что у науки
# «Ложный след» (`game/intel.INTEL_DECEPTION_STEP`), но своя — указы и науки
# складываются, а не подменяют друг друга.
DECEPTION_STEP = 0.10


def buff_code(code: str) -> str:
    """Код указа в таблице усилений: `decree:goncy`."""
    return DECREE_PREFIX + code


def short_code(buff: str):
    """Короткий код указа из кода усиления; None — это не указ."""
    if isinstance(buff, str) and buff.startswith(DECREE_PREFIX):
        return buff[len(DECREE_PREFIX):]
    return None


def active_from(buffs: dict) -> dict:
    """Указы из общего словаря усилений: {короткий код: до какого срока}."""
    out = {}
    for code, until in (buffs or {}).items():
        short = short_code(code)
        if short is not None:
            out[short] = int(until)
    return out


async def active(vk_id: int) -> dict:
    """Какие указы держатся у игрока сейчас."""
    import db

    return active_from(await db.get_active_buffs(vk_id))


async def until_of(vk_id: int, code: str):
    """До какого срока держится указ (None — не держится)."""
    import db

    return await db.get_buff_until(vk_id, buff_code(code))


def march_mult(active_codes) -> float:
    """«Гонцы»: во сколько раз короче поход и разведка."""
    return MARCH_SPEED if "goncy" in (active_codes or ()) else 1.0


def build_mult(active_codes) -> float:
    """«Указ о стройке»: во сколько раз короче стройка."""
    return BUILD_SPEED if "stroyka" in (active_codes or ()) else 1.0


def attack_mult(active_codes) -> float:
    """«Ратный устав»: множитель силы удара в походе."""
    return 1.0 + ATTACK_BONUS if "ratnyy_ustav" in (active_codes or ()) else 1.0


def defense_mult(active_codes) -> float:
    """«Засека»: множитель обороны города."""
    return 1.0 + DEFENSE_BONUS if "zaseka" in (active_codes or ()) else 1.0


def prod_mult(active_codes) -> float:
    """«Чистый оброк»: множитель добычи, оброка и дохода владений."""
    return 1.0 + PROD_BONUS if "chistyy_obrok" in (active_codes or ()) else 1.0


def deception_step(active_codes) -> float:
    """«Скрытый ход»: сколько к разбросу чужого доклада о тебе."""
    return DECEPTION_STEP if "skrytyy_hod" in (active_codes or ()) else 0.0


def resolve_decree(text):
    """Указ по названию из команды («указ гонцы», «указ о стройке»).

    None — не нашли: экран тогда называет весь список, а не гадает.
    """
    q = (text or "").strip().lower().replace("ё", "е")
    if not q:
        return None
    for d in DECREES:
        if q in (d.code, d.title.lower().replace("ё", "е")):
            return d
    for d in DECREES:
        for alias in (d.aliases or ()):
            if q == alias or alias.startswith(q) or q.startswith(alias):
                return d
    return None
