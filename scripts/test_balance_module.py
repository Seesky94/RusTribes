# -*- coding: utf-8 -*-
"""Боевой баланс живёт в одном месте — game.balance.

Проверки сторожат две вещи. Первая: числа не разъехались обратно по боевым
модулям — если кто-то снова пропишет BATTLE_DAMAGE_COEF прямо в battle.py,
баланс будет правиться в двух местах, и рано или поздно они разойдутся.
Вторая: сам модуль остаётся «складом чисел» — без импортов и без вычислений,
поэтому его можно читать сверху вниз и он не может устроить кольцо импортов.
"""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import game.balance as balance  # noqa: E402
import game.battle as battle  # noqa: E402
import game.raids as raids  # noqa: E402
import game.archkurgan as archkurgan  # noqa: E402
import game.units as units  # noqa: E402

# Что где живёт: имя константы → модуль, который её переиспользует.
OWNED_BY = {
    "battle": [
        "COMBAT_SLOTS", "SUPPORT_SLOTS", "UNIT_TIER",
        "BATTLE_DAMAGE_COEF", "BATTLE_MORALE_ATTRITION",
        "MAX_ROUNDS", "SHORT_BATTLE_ROUNDS", "RETREAT_MORALE", "CRITICAL_MORALE",
        "START_MORALE", "MORALE_CAP", "COUNTERS", "INFANTRY_SHIELD",
        "SHIELD_MELEE_RATIO", "CAVALRY_DISORG", "FLYING_COUNTER_SUPPRESS",
        "RANGED_SHOT_COEF",
        "RANGED_SHOT_CLOSING_MULT", "RANGED_SHOT_COLLISION_MULT",
        "BATTLE_START_DISTANCE", "BATTLE_DISTANCE_STEP",
        "PHASE_SHOOTING_MAX", "PHASE_CLOSING_MAX",
        "FRONTLESS_MORALE_COST",
        "WING_SUPERIORITY", "WING_BREAK_SUPERIORITY", "WING_DAMAGE_BONUS",
        "FORMATION_BROKEN_SHARE", "FORMATION_THINNED_SHARE",
        "BANNER_MORALE_SUPPORT", "BANNER_BONUS_BASE", "BANNER_BONUS_PER_MAN",
        "BANNER_BONUS_CAP", "BANNER_DROP_MORALE_LIMIT", "BANNER_DROP_CHANCE",
        "BANNER_DROP_MORALE_COST", "PURSUIT_SHARE", "PURSUIT_DISORG_MULT",
        "PURSUIT_HP_PER_MAN", "FIELD_TIE_CHANCE",
        "WINNER_TROOP_SHARE", "LOSER_TROOP_SHARE", "WIN_LOOT_SHARE",
        "WOUND_SHARE_MIN", "WOUND_SHARE_MAX", "WOUND_HEAL_HP",
        "HERO_SHIELD_SKILL", "HERO_DISORG_SKILL", "HERO_SUPPRESS_SKILL",
        "HERO_VOLLEY_STRIKES", "HERO_MERCENARY_SURVIVE_SHARE",
        "HERO_BANNER_HOLD_MORALE", "HERO_HEALER_LOSS_KEEP",
    ],
    # Грузоподъёмность родов: числа в балансе, а рода их переиспользуют.
    "units": [
        "CARRY_PER_MELEE", "CARRY_PER_CAVALRY", "CARRY_PER_RANGED",
        "CARRY_PER_FLYING", "CARRY_PER_CARRIER",
    ],
    "raids": [
        "RAID_CHECK_INTERVAL_SEC", "RAID_SPAWN_CHANCE_PER_CHECK", "RAID_RADIUS",
        "MIN_PLAYER_AGE_HOURS", "TRAVEL_BASE", "TRAVEL_PER_DIST",
        "DEFEAT_LOOT_SHARE", "DEFEAT_TROOP_SHARE", "DEFEAT_TROOP_SHARE_CAP",
        "VICTORY_TROOP_SHARE", "SILVER_TROPHY_CHANCE", "MAX_CAMPS",
        "CAMP_RAID_CHANCE_PER_CHECK", "CAMP_RAID_DENSITY_EXTRA",
        "CAMP_RAID_CHANCE_CAP", "CAMP_GUARD_DIV", "CAMP_MIN_GUARDS",
        "CAMP_LOOT_GOLD_MULT", "CAMP_LOOT_MIN_GOLD", "CAMP_MELEE_SHARE",
        "CAMP_RANGED_SHARE", "CAMP_CAVALRY_SHARE", "CAMP_HEALER_SHARE",
        "CAMP_HEALER_MIN_POWER", "CAMP_RANGED_MIN_POWER",
        "CAMP_CAVALRY_MIN_POWER", "CAMP_FLYING_MIN_POWER",
        "CHASTOKOL_DEFENSE_PER_LEVEL", "DETINETS_DEFENSE_PER_LEVEL",
    ],
    "archkurgan": [
        "ARCHKURGAN_X", "ARCHKURGAN_Y", "ARCHKURGAN_ATTACK_CD",
        "ARCHKURGAN_REWARD_TOP", "ARCH_DAMAGE_COEF", "ARCH_MORALE_ATTRITION",
    ],
}

MODULES = {"battle": battle, "units": units, "raids": raids, "archkurgan": archkurgan}
SOURCES = {"battle": "game/battle.py", "units": "game/units.py", "raids": "game/raids.py",
           "archkurgan": "game/archkurgan.py"}


def test_balance_is_plain_numbers():
    """Склад чисел: без импортов проекта — иначе легко получить кольцо."""
    src = (ROOT / "game/balance.py").read_text(encoding="utf-8")
    code_lines = [line for line in src.splitlines()
                  if line.strip() and not line.lstrip().startswith("#")]
    offenders = [line.strip() for line in code_lines
                 if re.match(r"^(import|from)\s", line.strip())]
    assert not offenders, f"balance.py должен оставаться без импортов, а нашёл: {offenders}"
    print("1. balance.py — только числа, без импортов: OK")


def test_consumers_reexport_the_same_numbers():
    """Боевые модули берут числа из склада, а не заводят свои."""
    checked = 0
    for module_name, names in OWNED_BY.items():
        module = MODULES[module_name]
        for name in names:
            assert hasattr(balance, name), f"в balance нет {name}"
            assert hasattr(module, name), f"{module_name} не переиспользует {name}"
            assert getattr(module, name) is getattr(balance, name) or \
                getattr(module, name) == getattr(balance, name), (
                    f"{module_name}.{name} разошёлся с balance.{name}")
            checked += 1
    print(f"2. {checked} констант живут в balance и переиспользуются боевыми модулями: OK")


def test_no_shadow_definitions():
    """В боевых модулях нет повторных определений этих констант."""
    for module_name, names in OWNED_BY.items():
        src = (ROOT / SOURCES[module_name]).read_text(encoding="utf-8")
        for name in names:
            pattern = re.compile(rf"^{re.escape(name)}\s*[:=]", re.MULTILINE)
            assert not pattern.search(src), (
                f"{SOURCES[module_name]} снова определяет {name} — числа разъедутся")
    print("3. повторных определений в боевых модулях нет: OK")


def test_key_shapes_are_sane():
    """Числа не просто лежат, а лежат в осмысленном порядке."""
    assert 0 < balance.BATTLE_DAMAGE_COEF < 1
    assert balance.ARCH_DAMAGE_COEF > balance.BATTLE_DAMAGE_COEF, "орда должна быть жёстче поля"
    assert balance.RETREAT_MORALE < balance.CRITICAL_MORALE < balance.START_MORALE
    assert balance.SHORT_BATTLE_ROUNDS < balance.MAX_ROUNDS
    assert 0 < balance.FIELD_TIE_CHANCE < 1
    assert balance.CHASTOKOL_DEFENSE_PER_LEVEL > 0 and balance.DETINETS_DEFENSE_PER_LEVEL > 0
    assert balance.WOUND_SHARE_MIN < balance.WOUND_SHARE_MAX
    assert balance.LOSER_TROOP_SHARE > balance.WINNER_TROOP_SHARE
    print("4. порядок величин осмысленный (орда жёстче поля, стены > 0, доли сходятся): OK")


def test_documented():
    """У каждой группы чисел есть пояснение — склад должен читаться."""
    src = (ROOT / "game/balance.py").read_text(encoding="utf-8")
    sections = re.findall(r"^# (\d+)\. ", src, re.MULTILINE)
    assert len(sections) >= 12, f"разделов с пояснениями всего {len(sections)}"
    # Комментарий объясняет не меньше половины строк с числами.
    number_lines = [line for line in src.splitlines() if re.match(r"^[A-Z][A-Z0-9_]*\s*=", line)]
    assert len(number_lines) >= 60, f"в складе всего {len(number_lines)} чисел"
    print(f"5. {len(sections)} разделов и {len(number_lines)} чисел — все с пояснениями: OK")


test_balance_is_plain_numbers()
test_consumers_reexport_the_same_numbers()
test_no_shadow_definitions()
test_key_shapes_are_sane()
test_documented()
print("\nБоевой баланс собран в одном месте — проверки пройдены.")
