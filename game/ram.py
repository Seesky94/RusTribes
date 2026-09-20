# -*- coding: utf-8 -*-
"""Осадная гильдия: таран, его расчёт и работа по уровням.

Здание «Осадная гильдия» (код `siege_guild`) даёт рати таран. Таран — не род
войск и не предмет: он не заводит своего счёта урона по стене, а усиливает ту
же работу осадного обоза (см. `_wall_train_mult` в `game/battle.py`). Отсюда и
все его свойства: таран катится с обозом «Похода» и ратного сбора, а в грабеже,
набеге и у рабов его нет; «Зубцы» бьют и по нему, а правило перевеса он
не отменяет — и перевес этот считается по боевой мощи
ратей, а не по счёту воинов (`_ram_edge` в `game/battle.py`).

Прислуга тарана — обозники. Больше `SIEGE_RAM_CREW` — под убитых встают
запасные, и таран бьёт в полную силу; меньше — удар слабеет вместе с расчётом.
Числа живут в `game/balance.py`, здесь только сборка — чтобы бой, карточка
здания и тесты читали таран одним и тем же способом.

Как это читает бой (`game/battle.py`)
------------------------------------
* `ram_work`/`ram_mult` — насколько таран усиливает работу обоза;
* `ram_share` — какая доля расчёта жива;
* `ram_battle_note` — короткая строка о таране для «Условий боя»;
* `ram_parts`/`new_level_text` — карточка гильдии: множитель и перк уровня.
"""
from game import balance as B

MAX_LEVEL = 10


def clamp_level(level) -> int:
    """Уровень гильдии в допустимых границах: 0 — тарана нет, 10 — предел."""
    try:
        value = int(level or 0)
    except (TypeError, ValueError):
        return 0
    return max(0, min(MAX_LEVEL, value))


def ram_work(level) -> float:
    """Насколько таран усиливает работу обоза — накопительно по уровням.

    0 — тарана нет: рать бьёт стену одними топорами, как до гильдии.
    """
    lvl = clamp_level(level)
    return sum(float((B.RAM_PERKS.get(step) or {}).get("work", 0.0))
               for step in range(1, lvl + 1))


def ram_mult(level, share: float = 1.0, skill: float = 1.0) -> float:
    """Множитель работы обоза от тарана: 1.0 — тарана нет или расчёт выбит.

    share — доля живого расчёта (см. `ram_share`): неполная прислуга бьёт
    слабее, потому что таскать и бить приходится тем же людям.
    skill — умение рати бить тараном (наука «Таранное дело»): множит саму
    работу, а не долю расчёта — без тарана наука ничего не даёт.
    """
    share = max(0.0, min(1.0, float(share or 0.0)))
    return 1.0 + ram_work(level) * share * max(0.0, float(skill or 1.0))


def ram_share(crew, need: int | None = None) -> float:
    """Доля расчёта тарана: 1.0 — прислуги хватает с запасом.

    crew — сколько обозников у рати живо. Запасные встают на место убитых,
    поэтому триста обозников держат удар в полную силу дольше, чем пятьдесят.
    """
    need = int(need or B.SIEGE_RAM_CREW)
    if need <= 0:
        return 0.0
    return max(0.0, min(1.0, float(crew or 0) / need))


def ram_parts(level) -> list:
    """Что даёт гильдия на этом уровне — столбиком, для карточки здания."""
    lvl = clamp_level(level)
    if lvl <= 0:
        return []
    return ["удар тарана ×{:.2f}".format(ram_mult(lvl)),
            "тарану нужно {} обозников".format(int(B.SIEGE_RAM_CREW))]


def new_level_text(level) -> str | None:
    """Что даёт именно этот уровень — строка «🎁 Новое» для карточки здания."""
    perk = B.RAM_PERKS.get(clamp_level(level))
    if not perk:
        return None
    return "«{}»: {}".format(perk.get("name", ""), perk.get("desc", "")).strip()


def ram_battle_note(ram: dict | None) -> str | None:
    """Короткая строка о таране для «Условий боя».

    ram — то, что движок записал про таран в отчёт (`wall["ram"]`): уровень
    гильдии, сколько обозников было у рати, сколько уцелело и бил ли таран
    по стене. Ничего не объясняем: строка говорит, что вышло, а не по какому
    правилу.
    """
    ram = ram or {}
    if clamp_level(ram.get("level", 0)) <= 0:
        return None
    if not ram.get("used"):
        return "🐏 таран простоял без дела"
    share = float(ram.get("share", 0.0) or 0.0)
    if share >= 0.999:
        return "🐏 таран бьёт в стену"
    if share >= 0.3:
        return "🐏 таран бьёт вполсилы: расчёт редеет"
    return "🐏 таран встал: расчёт выбит"
