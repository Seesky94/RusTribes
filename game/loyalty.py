"""Верность рати — видимая мера недоплаты жалования и уход рати по ней.

Раньше уход двигал невидимый дробный счётчик: игрок видел, что войско тает, и
не видел ни почему, ни когда это кончится. Теперь у рати есть **верность** —
число от 100 до 0. Покуда казна платит сполна, она возвращается; покуда
жалование не покрывается, тает. Выше `LOYALTY_SAFE` уходить некому, ниже рать
расходится долей, и с каждым потерянным очком уход сильнее.

Имя выбрано не в честь боевого «духа»: дух был скрытой величиной, решавшей
сечу, и его убрали из игры 22.09 как непонятный игроку. Верность — не про бой,
а про жалование, и она видна там, где игрок и смотрит на войско: в «Армии» и в
профиле, а весть об уходе называет её словом и числом.

Числа меры — в `game/balance.py` (блок «ВЕРНОСТЬ РАТИ»), здесь только счёт.
"""

from game.balance import (
    DESERTION_MAX_PER_HOUR, LOYALTY_FALL_PER_HOUR, LOYALTY_MAX,
    LOYALTY_RISE_PER_HOUR, LOYALTY_SAFE,
)

# Ступени верности: от 100 вниз, каждая со своим словом. Все слова — про то,
# как рать смотрит на дело, а не про то, что она уже делает: «ропщет» значит
# «жалуется, но стоит», «не удержать» — «держать её больше нечем».
#
# На экран слова не идут (14.10): игрок видит меру числом, а слово рядом с ним
# читалось как уточнение к числу. Ступень осталась в деле — по ней решается,
# когда о перемене говорить (см. `loyalty_news`), — но не в строке ответа.
LOYALTY_WORDS = (
    (90, "верна"),
    (70, "твёрда"),
    (45, "ропщет"),
    (15, "готова разойтись"),
    (0, "не удержать"),
)


def clamp(value: float) -> float:
    """Верность живёт в границах 0…100 — и ни на волос за них."""
    return max(0.0, min(float(LOYALTY_MAX), float(value)))


def start_value() -> float:
    """С какой верностью рать начинает службу."""
    return float(LOYALTY_MAX)


def from_player(player) -> float:
    """Верность из строки игрока: записям без неё — полную."""
    value = None
    if player is not None:
        try:
            value = player["loyalty"]
        except (KeyError, IndexError, TypeError):
            value = None
    return start_value() if value is None else clamp(value)


def next_loyalty(loyalty: float, unpaid_share: float, delta_h: float) -> float:
    """Верность после тика: тает от недоплаты и возвращается от выплат.

    Считается по часам, а не по тикам: тик случается на каждом нажатии, и
    «по тику» верность таяла бы тем быстрее, чем чаще игрок пишет боту.
    Недоплата взята долей от жалования (`unpaid_gold / due_gold`), поэтому
    малая задержка не роняет верность разом: на недоплате в 40% она стоит на
    месте — ровно там, где возврат и убыль равны.
    """
    if delta_h <= 0:
        return clamp(loyalty)
    share = max(0.0, min(1.0, float(unpaid_share or 0.0)))
    step = (LOYALTY_RISE_PER_HOUR
            - (LOYALTY_RISE_PER_HOUR + LOYALTY_FALL_PER_HOUR) * share) * delta_h
    return clamp(float(loyalty) + step)


def desertion_rate(loyalty: float) -> float:
    """Какую долю рати уводит час недоплаты при такой верности.

    До безопасной черты — ноль: рать ропщет, но стоит. Ниже — растёт по
    квадрату потерянных очков, поэтому уход начинается робко (сотые доли
    процента в час) и разгоняется к дну: там уже всякий час заметен.
    """
    value = float(loyalty)
    if value >= LOYALTY_SAFE:
        return 0.0
    if value <= 0:
        return float(DESERTION_MAX_PER_HOUR)
    lack = (LOYALTY_SAFE - value) / LOYALTY_SAFE
    return float(DESERTION_MAX_PER_HOUR) * lack * lack


def _loyalty_at(before: float, after: float, fraction: float) -> float:
    """Где была верность внутри прошедшего срока (она менялась ровно)."""
    return float(before) + (float(after) - float(before)) * fraction


def desertion_over(before: float, after: float, units: int, delta_h: float,
                   carry: float = 0.0) -> tuple:
    """Сколько воинов уходит за прошедший срок и сколько доли осталось.

    Идём по сроку часами, а не одним махом: за длинный тик (игрок не заходил
    сутки) верность успевает и упасть, и подняться, а уход считается по той
    верности, что стояла в этот час. Иначе двенадцать часов решались бы
    последним, самым худшим очком: рать, которой неделю не платили и которой
    вдруг заплатили, разбегалась бы уже на выплате.

    Уходят целые воины, а доля копится в общем дробном запасе (`res_frac`)
    в `game/tick`: без него частое нажатие «меню» избавляло бы рать от ухода
    вовсе — сотня тиков по полминуты не дала бы ни одного целого воина.
    """
    if units <= 0 or delta_h <= 0:
        return 0, float(carry or 0.0)
    left = float(delta_h)
    passed = 0.0
    owed = float(carry or 0.0)
    while left > 1e-9:
        step = min(1.0, left)
        mid = _loyalty_at(before, after, (passed + step / 2) / delta_h)
        owed += int(units) * desertion_rate(mid) * step
        passed += step
        left -= step
    quota = int(owed)
    return quota, round(owed - quota, 4)


def loyalty_word(loyalty: float) -> str:
    """Ступень верности: от «верна» до «не удержать» — для вести, не для экрана."""
    value = float(loyalty)
    for floor, word in LOYALTY_WORDS:
        if value >= floor:
            return word
    return LOYALTY_WORDS[-1][1]


def loyalty_text(loyalty: float) -> str:
    """«62»: мера числом — без слова-приписки рядом.

    Слово ступени стояло здесь хвостом («62 — твёрда») и читалось как уточнение
    к числу: игрок сам сказал убрать (14.10). Числа довольно: та же мера, одна
    строка, ни одного слова, которого он не спрашивал.
    """
    return "{}".format(int(float(loyalty)))


def _per_hour(value: float) -> str:
    """Малая потеря — долей, большая — целым: «0.4 в час», «92 в час»."""
    return "{:.0f}".format(value) if value >= 10 else "{:.1f}".format(value)


def desertion_note(units: int, loyalty: float) -> str:
    """Сколько рать теряет в час — или пусто, покуда уходить некому."""
    rate = desertion_rate(loyalty)
    if rate <= 0 or int(units) <= 0:
        return ""
    return "уходит около {} в час".format(_per_hour(int(units) * rate))


def army_loyalty_lines(loyalty: float, units: int) -> list:
    """Строки о верности для сводки: мера числом и, ниже черты, цена ухода."""
    lines = [loyalty_text(loyalty)]
    note = desertion_note(units, loyalty)
    if note:
        lines.append(note)
    return lines


def loyalty_news(old: float, new: float) -> str:
    """Весть о перемене в верности — только когда сменилась ступень.

    Слово меняется редко (пять ступеней на сотню очков), поэтому весть не
    спамит: рать переходит из «ропщет» в «готова разойтись» — и об этом
    говорится один раз, а не на каждом очке.
    """
    if abs(float(new) - float(old)) < 1e-9:
        return ""
    if loyalty_word(float(new)) == loyalty_word(float(old)):
        return ""
    emoji = "🚩" if float(new) < float(old) else "🤝"
    return "{} Верность рати: {}.".format(emoji, loyalty_text(float(new)))
