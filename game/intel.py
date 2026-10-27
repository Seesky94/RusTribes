# -*- coding: utf-8 -*-
"""Донесения о чужом войске: почему числа в них никогда не бывают точными.

В игре нет ни одного донесения, которое показывает войско врага до последнего
воина. Это не недоделка, а правило: точную разведку можно только купить
удачей, и удача никогда не бывает полной.

Точность доклада зависит от двух сторон сразу:

* 🔍 **Гильдия разведчиков у смотрящего** — каждый уровень сужает разброс
  на 3%: дозор видит и считает лучше;
* 📖 **«Ясновидение» у смотрящего** — вдвое сужает разброс;
* 🗝 **Тайная служба того, за кем смотрят** — наоборот, смущает доклад:
  каждый её уровень добавляет 4% к разбросу, а наука «Тайная стража»
  усиливает эту ложь на треть;
* **пол 5%** — даже полностью развитый игрок получает числа «почти точные»,
  но не точные; **потолок 60%** — смутный доклад остаётся докладом, а не
  выдумкой.

Числа в донесении искажаются одним множителем на весь доклад (а не по роду
войск вразнобой): доклад — это один наблюдатель, и ошибается он в одну
сторону. Поэтому «около 500 пехотинцев, около сотни всадников, всего около
шестисот воинов» сходится.

**Проценты игроку не показывают.** Донесение говорит живой оценкой: «около
тысячи всадников», а не «~1360 (±30%)». Точность несёт само слово — «дозор:
счёт почти в точности» против «дозор: счёт грубый, больше слухи», — а числа
округлены до круглых и названы по-человечески (см. `living_number`,
`living_units`, `living_total`). Резать доклад грубо или тонко решает тот же
разброс: чем развитее смотрящий, тем мельче его шаг округления.
"""

import random

# Разброс без гильдии и без чужой Тайной службы: грубо, но правдоподобно.
INTEL_BASE_SPREAD = 0.32
# Сколько разброса снимает уровень своей Гильдии разведчиков.
INTEL_GUILD_STEP = 0.025
# Сколько разброса добавляет уровень чужой Тайной службы.
INTEL_ANTISPY_STEP = 0.04
# «Ложный след»: свой шаг смуты, который работает и без Тайной службы —
# иначе наука за 160 очков молчала бы у игрока без постройки.
INTEL_DECEPTION_STEP = 0.07
# Пол: доклад никогда не становится точным счётом.
INTEL_SPREAD_MIN = 0.03
# Потолок: смутный доклад остаётся докладом, а не выдумкой.
INTEL_SPREAD_MAX = 0.60


def _clamp_level(level) -> int:
    try:
        value = int(level or 0)
    except (TypeError, ValueError):
        return 0
    return max(0, min(10, value))


def intel_spread(scout_guild_level=0, my_sciences=(), antispy_level=0,
                 their_sciences=(), their_decrees=()) -> float:
    """Разброс доклада (±доля от истины).

    scout_guild_level — своя Гильдия разведчиков, my_sciences — свои науки
    (важно «Ясновидение»), antispy_level, their_sciences и their_decrees —
    Тайная служба, науки и указы того, о ком докладывают.
    """
    from game import decrees as decree_mod
    from game.sciences import antispy_multiplier, deception_multiplier

    spread = INTEL_BASE_SPREAD - INTEL_GUILD_STEP * _clamp_level(scout_guild_level)
    if "yasnoglazie" in set(my_sciences or ()):
        spread *= 0.5
    their = set(their_sciences or ())
    # «Ложный след» у цели: чужие доклады о ней грубее. Свой след работает и
    # без Тайной службы, а с ней — умножает её смуту.
    dec = deception_multiplier(their)
    if dec != 1.0:
        spread += INTEL_DECEPTION_STEP
    # «Скрытый ход» — указ Учёного двора: своя смута поверх науки.
    # Складывается с «Ложным следом», а не заменяет его: наука — вечная
    # привычка, указ — несколько часов.
    anti = _clamp_level(antispy_level)
    if anti:
        spread += INTEL_ANTISPY_STEP * anti * antispy_multiplier(their) * dec
    spread += decree_mod.deception_step(their_decrees)
    return round(min(INTEL_SPREAD_MAX, max(INTEL_SPREAD_MIN, spread)), 4)


def intel_pct(spread: float) -> int:
    """Разброс в процентах — то, что показывают игроку: «±30%»."""
    return int(round(max(0.0, float(spread or 0)) * 100))


def intel_tag(spread: float) -> str:
    """Короткая пометка о качестве доклада: «±30%»."""
    return "±{}%".format(intel_pct(spread))


def intel_note(spread: float) -> str:
    """Словами: насколько доклад примерный.

    Ни одно из слов не обещает точности: даже «почти точно» — это ±5%,
    а не точный счёт.
    """
    pct = intel_pct(spread)
    if pct >= 45:
        return "слухи"
    if pct >= 25:
        return "примерно"
    return "почти точно"


def intel_phrase(spread: float) -> str:
    """Как доклад называется в тексте — словами, без процентов.

    Точность видна по самому слову: у развитого смотрящего «счёт почти
    в точности», у смутного — «больше слухи». Проценты нужны только
    разработчику (intel_pct/intel_tag), игроку их не показывают.
    """
    note = intel_note(spread)
    if note == "почти точно":
        return "дозор: счёт почти в точности"
    if note == "слухи":
        return "дозор: счёт грубый, больше слухи"
    return "дозор: счёт на глаз"


# ── Живые оценки ────────────────────────────────────────────────────────────
# Донесение не называет число до воина: оно говорит «около тысячи всадников».
# Числа округляются до круглых, тысячи называются словами, а шаг округления
# даёт тот же разброс: смутному докладу — крупный, ясному — мелкий.

_UNDER_TEN = "меньше десятка"
# Круглые числа тысячами — по-человечески: «около двух тысяч», а не «около 2000».
_THOUSANDS = {1: "тысячи", 2: "двух тысяч", 3: "трёх тысяч", 4: "четырёх тысяч",
              5: "пяти тысяч", 6: "шести тысяч", 7: "семи тысяч", 8: "восьми тысяч",
              9: "девяти тысяч"}


def _living_step(count: int, spread: float) -> int:
    """Шаг округления донесения: чем яснее доклад, тем мельче шаг."""
    if spread <= 0.10:
        return 25 if count >= 100 else 10
    if spread <= 0.30:
        return 50 if count >= 100 else 10
    return 100 if count >= 100 else 25


def _thousands(count: int, spread: float) -> str:
    """Тысячи словами: «полторы тысячи», «около трёх тысяч»."""
    step = 100 if spread <= 0.10 else 500 if spread <= 0.30 else 1000
    value = max(1000, int(round(count / step) * step))
    whole, rest = divmod(value, 1000)
    if rest == 0:
        return _THOUSANDS.get(whole) or "{} тысяч".format(whole)
    if rest == 500:
        if whole == 1:
            return "полутора тысяч"
        head = (_THOUSANDS.get(whole) or "{}".format(whole)).split()[0]
        return "{} с половиной тысяч".format(head)
    # Шаг сотен оставляет десятую долю тысячи: «около 1,4 тысячи».
    return "{},{:01d} тысячи".format(whole, rest // 100)


def living_number(count: int, spread: float) -> str:
    """Живая оценка числа: «около тысячи», «меньше десятка», «около 350».

    Ноль так не называют: нет войска — нет и строки в донесении (пустая
    строка, которую вызывающий пропускает).
    """
    n = int(count or 0)
    if n <= 0:
        return ""
    if n < 10:
        return _UNDER_TEN
    if n >= 1000:
        return "около " + _thousands(n, spread)
    step = _living_step(n, spread)
    value = int(round(n / step) * step)
    if value >= 1000:
        # 995 округляется к 1000 — и называть это надо «около тысячи»,
        # а не «около 1000»: доклад не показывает точных чисел.
        return "около " + _thousands(value, spread)
    return "около {}".format(value)


def living_units(army: dict, spread: float) -> list:
    """Состав донесения: «около 400 пехотинцев», «около тысячи всадников».

    Род называется так, как его зовут в донесении (`UnitSlot.intel_word`),
    а не как в списке найма: «пехотинцы», «всадники», «стрелки».
    """
    from game.units import UNIT_BY_CODE

    lines = []
    for slot, count in (army or {}).items():
        word = getattr(UNIT_BY_CODE.get(slot), "intel_word", "") or str(slot)
        value = living_number(count, spread)
        if value:
            lines.append("{} {}".format(value, word))
    return lines


def living_total(total: int, spread: float) -> str:
    """Всего воинов в донесении: «около тысячи воинов» (или пусто — нет войска)."""
    value = living_number(total, spread)
    return "{} воинов".format(value) if value else ""


# ── Груз чужого обоза ──────────────────────────────────────────────────────
# Дозор видит возы, но не накладные: сколько в них — он прикидывает так же,
# как и число воинов. Ресурсы здесь в родительном падеже: «около 300 золота»,
# как «около тысячи всадников» выше.
CARGO_WORDS = (("gold", "золота"), ("wood", "дерева"), ("grain", "еды"),
               ("stone", "камня"), ("iron", "железа"), ("silver", "серебра"))


def approx_cargo(res: dict, spread: float, rng=random) -> dict:
    """Примерный груз обоза: по ресурсам, одним множителем на весь доклад.

    Точного числа не знает и сам возчик (сверху навалили, по дороге растрясло),
    поэтому груз идёт тем же счётом, что и рать: один наблюдатель — одна ошибка.
    """
    res = {key: int(value or 0) for key, value in (res or {}).items() if value}
    if not res:
        return {}
    k = skew(spread, rng)
    return {key: approx_count(value, k, spread) for key, value in res.items()}


def living_cargo(cargo: dict, spread: float) -> list:
    """Груз обоза словами: «около 300 золота, около двух тысяч дерева»."""
    lines = []
    for key, word in CARGO_WORDS:
        value = living_number((cargo or {}).get(key, 0), spread)
        if value:
            lines.append("{} {}".format(value, word))
    return lines


def _round_step(count: int, spread: float) -> int:
    """Насколько грубо округлять число: чем смутнее доклад, тем крупнее шаг.

    Шаг не может быть больше четверти самого числа — иначе «~5 воинов» про
    отряд из семи читалось бы как пустой отряд.
    """
    if spread >= 0.45:
        step = 50
    elif spread >= 0.30:
        step = 25
    elif spread >= 0.15:
        step = 10
    else:
        step = 5
    return min(step, max(1, int(count) // 4)) or 1


def approx_count(count: int, k: float, spread: float) -> int:
    """Приблизить одно число: множитель k общий на весь доклад."""
    count = int(count or 0)
    if count <= 0:
        return 0
    value = count * k
    step = _round_step(count, spread)
    if step > 1:
        value = round(value / step) * step
    return max(1, int(round(value)))


def approx_total(count: int, spread: float, rng=random) -> int:
    """Приблизить отдельное число с собственным множителем доклада."""
    return approx_count(count, skew(spread, rng), spread)


def report_rng(*parts) -> random.Random:
    """Жребий доклада: один и тот же для одного смотрящего и одной цели.

    Иначе донесение перебрасывалось бы на каждом открытии экрана, и игрок,
    понажимав «Походы» двадцать раз, усреднял бы оценки до точного счёта —
    а дозор затем и на глаз, чтобы числа не выдавали чужую рать до воина.
    Час в ключе — чтобы доклад не застыл на весь век рати: раз в час слух
    обновляется сам.

    В ключе нет смотрящего: про одну и ту же рать все видят одну и ту же
    ошибку, а расходятся только в точности своего глаза. Иначе братчина
    из десятка разведчиков усреднила бы доклады друг друга до той же
    точности, какой ни один из них не добился бы в одиночку.
    """
    import hashlib
    import time

    hour = int(time.time() // 3600)
    key = "|".join(str(part) for part in (*parts, hour))
    return random.Random(int(hashlib.sha256(key.encode("utf-8")).hexdigest()[:16], 16))


def skew(spread: float, rng=random) -> float:
    """Множитель доклада: один на всю рать, а не по роду войск вразнобой."""
    spread = max(0.0, float(spread or 0))
    if spread <= 0:
        return 1.0
    return rng.uniform(1.0 - spread, 1.0 + spread)


def approx_army(army: dict, spread: float, rng=random) -> dict:
    """Примерный состав чужой рати: по родам, одним множителем на доклад."""
    army = {slot: int(c or 0) for slot, c in (army or {}).items() if c}
    if not army:
        return {}
    k = skew(spread, rng)
    return {slot: approx_count(c, k, spread) for slot, c in army.items()}


def approx_army_lines(army: dict, spread: float, rng=random) -> tuple:
    """Приблизить рать и вернуть (состав, всего воинов) — числа сходятся."""
    guess = approx_army(army, spread, rng)
    return guess, sum(guess.values())


# --- Кто смотрит и за кем -----------------------------------------------
# Экранам нужен один и тот же расчёт: свои средства смотреть и чужая
# хитрость, которой от доклада прячутся. Держим их здесь, чтобы карточка
# города, «Походы» и предупреждение о рати считали доклад одинаково.


async def viewer_intel(vk_id: int) -> dict:
    """Свои средства смотреть: уровень Гильдии разведчиков и науки."""
    import db

    levels = await db.get_levels(vk_id)
    return {
        "vk_id": int(vk_id),
        "guild": int(levels.get("scout_guild", {}).get("level", 0) or 0),
        "sciences": await db.get_sciences(vk_id),
    }


async def target_deception(target_vk_id: int) -> dict:
    """Чужая хитрость: Тайная служба, науки и указы того, за кем смотрим."""
    import db
    from game import decrees as decree_mod

    levels = await db.get_levels(target_vk_id)
    return {
        "vk_id": int(target_vk_id),
        "antispy": int(levels.get("antispy_guild", {}).get("level", 0) or 0),
        "sciences": await db.get_sciences(target_vk_id),
        "decrees": set(await decree_mod.active(target_vk_id)),
    }


def spread_of(viewer: dict, target: dict | None = None) -> float:
    """Разброс доклада игрока о цели (или о глуши — без чужой службы)."""
    viewer = viewer or {}
    target = target or {}
    return intel_spread(viewer.get("guild", 0), viewer.get("sciences") or (),
                        target.get("antispy", 0), target.get("sciences") or (),
                        target.get("decrees") or ())


def antispy_extra_pct(level) -> int:
    """Сколько разброса добавляет Тайная служба такого уровня (в процентах)."""
    return int(round(INTEL_ANTISPY_STEP * _clamp_level(level) * 100))
