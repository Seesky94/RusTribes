# -*- coding: utf-8 -*-
"""Стена городища: прочность, перки уровней и пролом.

Здание «Стена» (код остался старым — `chastokol`, чтобы не трогать уже
построенные уровни в базе) — не просто процент обороны. У стены есть
прочность, которую осаждающие снимают ходами, и десять уровней, каждый со
своим перком. Числа живут в `game/balance.py`, здесь только сборка — чтобы
бой, экраны и тесты читали стену одним и тем же способом.

Как это читает бой (`game/battle.py`)
------------------------------------
* Прочность — `wall_hp(level, learned)`: её снимают пехота с топорами и
  осадный обоз (марш «Осада»), пока не сделают пролом.
* Перки — `wall_perks(level)`: залп и укрытие лучников на стене, подавление
  обхода крыльев, гибель штурмующих на лестницах, прочность и мягкость пролома.
* Пока стена цела, она усиливает оборону (`wall_defense_mult`), а после
  пролома не даёт уже ничего — кроме тех уровней, что держат лучников на
  стене ещё несколько ходов.
"""
from game import balance as B

MAX_LEVEL = 10


def clamp_level(level) -> int:
    """Уровень стены в допустимых границах: 0 — стены нет, 10 — предел."""
    try:
        value = int(level or 0)
    except (TypeError, ValueError):
        return 0
    return max(0, min(MAX_LEVEL, value))


def wall_hp(level, learned=None) -> int:
    """Прочность стены: таблица уровня плюс «Земляной вал»/«Ров» и «Крепостное дело».

    learned — либо набор изученных наук, либо готовый признак (bool). Наука
    «Крепостное дело» усиливает саму стену, а не общую оборону: раньше она
    давала +20% обороны независимо от того, стоит ли во дворе хоть один тын.
    """
    lvl = clamp_level(level)
    if lvl <= 0:
        return 0
    hp = B.WALL_HP.get(lvl, B.WALL_HP[max(B.WALL_HP)])
    hp *= 1 + wall_bonus("hp", lvl)
    if _learned(learned):
        hp *= 1 + B.WALL_LEARNED_HP_MULT
    return int(round(hp))


def wall_perks(level) -> dict:
    """Перки уровня: накопительно всё, что дали уровни до него.

    Ключи — числа перка (см. `WALL_PERKS` в balance.py). Нет перка — нет ключа;
    бой читает их через `.get`, поэтому «пустого» значения не бывает.
    """
    lvl = clamp_level(level)
    out: dict = {"level": lvl, "defense": wall_defense_mult(lvl)}
    for step in range(1, lvl + 1):
        perk = B.WALL_PERKS.get(step) or {}
        for key, value in perk.items():
            if key in ("name", "desc"):
                if value:
                    out["name"] = value
                    out["desc"] = perk["desc"]
                continue
            if key in ("stone",):
                out[key] = bool(value)
            elif key == "hold":
                out[key] = max(out.get(key, 0), int(value))
            else:
                out[key] = out.get(key, 0.0) + float(value)
    return out


def wall_bonus(key: str, level) -> float:
    """Суммарная добавка одного перка по всем уровням до указанного."""
    lvl = clamp_level(level)
    total = 0.0
    for step in range(1, lvl + 1):
        perk = B.WALL_PERKS.get(step) or {}
        value = perk.get(key)
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            total += float(value)
    return total


def wall_defense_mult(level) -> float:
    """Множитель силы обороны от стены (пока стена цела)."""
    return 1 + B.WALL_DEFENSE_PER_LEVEL * clamp_level(level)


def level_name(level) -> str | None:
    """Название уровня: «Ограда», «Бойницы», «Земляной вал»…"""
    lvl = clamp_level(level)
    perk = B.WALL_PERKS.get(lvl)
    return (perk or {}).get("name")


def wall_title(level) -> str:
    """Короткая подпись стены: «Стена ур. 5 «Котлы со смолой»»."""
    lvl = clamp_level(level)
    if lvl <= 0:
        return "Стены нет"
    name = level_name(lvl)
    return "Стена ур. {}{}".format(lvl, " «{}»".format(name) if name else "")


def defense_parts(level, learned=None) -> list:
    """Что даёт стена на этом уровне — списком, без повторов в вызывающих местах.

    learned — науки владельца: «Крепостное дело» крепит саму стену, поэтому
    прочность в списке настоящая, а не табличная.
    """
    lvl = clamp_level(level)
    if lvl <= 0:
        return []
    perks = wall_perks(lvl)
    parts = ["оборона города +{}%".format(round(B.WALL_DEFENSE_PER_LEVEL * lvl * 100)),
             "прочность стены {}".format(wall_hp(lvl, learned))]
    if perks.get("shot"):
        parts.append("залп со стены +{}%".format(round(perks["shot"] * 100)))
    if perks.get("cover"):
        parts.append("стрелы врага по лучникам на стене слабее на {}%".format(
            round(perks["cover"] * 100)))
    if perks.get("ladder"):
        parts.append("штурмующие гибнут на лестницах")
    if perks.get("wing"):
        parts.append("враг не может обойти крылья")
    if perks.get("train_harass"):
        parts.append("залп со стены бьёт осадный обоз")
    if perks.get("hold"):
        parts.append("лучники держатся на стене ещё {} хода после пролома".format(
            int(perks["hold"])))
    if perks.get("stone"):
        parts.append("без осадного обоза пролома не сделать")
    return parts


def defense_lines(level, learned=None, head=None) -> list:
    """Стена столбиком: уровень и под ним каждое усиление своей строкой.

    Одной строкой стена на верхних уровнях уезжала далеко вправо — «оборона
    +30% · прочность 3640 · залп со стены +15% · входящий залп −10% · штурмующие
    гибнут на лестницах · обход крыльев подавлен · …» — и читалась в лучшем
    случае наполовину. Стены нет — нет и строк (пустой список).

    head — своя первая строка: карточке здания нужен «Параметр», карточке
    города и разведке — «🏰 Стена ур. 6 «Башня»».
    """
    lvl = clamp_level(level)
    if lvl <= 0:
        return []
    from game.textfmt import bullets
    return [head or wall_title(lvl), bullets(defense_parts(lvl, learned))]


def new_level_text(level) -> str | None:
    """Что даёт именно этот уровень — для карточки улучшения."""
    perk = B.WALL_PERKS.get(clamp_level(level))
    if not perk:
        return None
    return "«{}»: {}".format(perk.get("name", ""), perk.get("desc", "")).strip()


def _learned(learned) -> bool:
    """Наука «Крепостное дело»: принимаем и набор наук, и готовый признак."""
    if learned is None:
        return False
    if isinstance(learned, bool):
        return learned
    try:
        return "krepostnoe" in learned
    except TypeError:
        return False
