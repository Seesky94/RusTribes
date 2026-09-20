# -*- coding: utf-8 -*-
"""Усиления игрока работают и считаются одинаково для обеих сторон.

Каждый источник усилений (артефакты, знамёна, Двор волхвов, науки, витязи)
должен реально менять исход боя в свою сторону — и доставаться обеим ратям,
а не только нападающему. Здесь проверяются и сами усиления, и симметрия:
одинаковая рать с одинаковыми усилениями с обеих сторон обязана дать
одинаковую боевую меру и почти жребий.
"""
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from game.battle import resolve_pvp, split_army

MIRROR = {"melee": 400, "ranged": 150, "cavalry": 120, "flying": 40, "carrier": 200,
          "healer": 20, "caster": 10}
SAMPLES = 60
ROOT = Path(__file__).resolve().parents[1]


def _battle(atk, deff, **kw):
    """Обёртка над resolve_pvp: рать делится на строй и тыл, как в игре."""
    combat, support = split_army(dict(atk))
    return resolve_pvp(combat, support, dict(deff), kw.pop("chastokol_level", 0),
                       march_kind=kw.pop("march_kind", "intercept"),
                       field=kw.pop("field", True), **kw)


def _stats(atk_buffs=None, def_buffs=None, atk_banner=1.0, def_banner=1.0,
           atk_art=1.0, def_art=1.0, atk_learned=None, def_learned=None):
    wins = 0
    lost_a = lost_d = 0
    power_a = power_d = 0.0
    for seed in range(SAMPLES):
        random.seed(seed * 7919 + 13)
        report = _battle(MIRROR, MIRROR,
                         atk_buffs=atk_buffs, def_buffs=def_buffs,
                         atk_banner_mult=atk_banner, def_banner_mult=def_banner,
                         atk_art_attack=atk_art, def_art_defense=def_art,
                         atk_learned=atk_learned, def_learned=def_learned)
        wins += 1 if report["won"] else 0
        lost_a += sum(report["losses_a"].values())
        lost_d += sum(report["losses_d"].values())
        power_a += report["power_a"]
        power_d += report["power_d"]
    return {"rate": wins / SAMPLES, "lost_a": lost_a / SAMPLES, "lost_d": lost_d / SAMPLES,
            "power_a": power_a / SAMPLES, "power_d": power_d / SAMPLES}


def test_sciences_health_helps_attack_too():
    """«Воинство» — здоровье всех воинов: усиливает и удар, а не только оборону.

    Раньше наука жила только в defense_power: защитник получал +10%, а тот же
    игрок в атаке — ничего, хотя здоровье входит в боевую меру обоих.
    """
    from game.estates import attack_measure, attack_power
    army = {"melee": 300, "ranged": 80}
    base_measure = attack_measure(army, set())
    up_measure = attack_measure(army, {"voinstvo"})
    assert up_measure > base_measure, (up_measure, base_measure)
    assert 1.05 < up_measure / base_measure < 1.15, (up_measure, base_measure)
    assert attack_power(army, {"voinstvo"}) > attack_power(army, set())
    print("7. «Воинство» усиливает и удар, и оборону: OK")


def test_artefacts_work_for_both_sides():
    base = _stats()
    atk_up = _stats(atk_art=1.40)
    def_up = _stats(def_art=1.40)
    assert atk_up["rate"] > base["rate"], f"меч не усилил атаку: {atk_up['rate']:.0%} vs {base['rate']:.0%}"
    assert atk_up["power_a"] > base["power_a"], (atk_up["power_a"], base["power_a"])
    assert def_up["rate"] < base["rate"], f"кольчуга не усилила оборону: {def_up['rate']:.0%} vs {base['rate']:.0%}"
    assert def_up["power_d"] > base["power_d"], (def_up["power_d"], base["power_d"])
    print(f"1. артефакты: атака {base['rate']:.0%} → с мечом {atk_up['rate']:.0%}; "
          f"с кольчугой {def_up['rate']:.0%}: OK")


def test_banners_work_for_both_sides():
    base = _stats()
    atk_up = _stats(atk_banner=1.20)
    def_up = _stats(def_banner=1.20)
    assert atk_up["rate"] > base["rate"], (atk_up["rate"], base["rate"])
    assert def_up["rate"] < base["rate"], (def_up["rate"], base["rate"])
    print(f"2. знамёна: атака {base['rate']:.0%} → {atk_up['rate']:.0%} с наступательным; "
          f"{def_up['rate']:.0%} с оборонным: OK")


def test_volkhvy_work_for_both_sides():
    base = _stats()
    atk_up = _stats(atk_buffs={"attack": 0.05, "health": 0.05})
    def_up = _stats(def_buffs={"health": 0.05, "armor": 1})
    assert atk_up["rate"] > base["rate"] and atk_up["power_a"] > base["power_a"], (atk_up, base)
    assert def_up["rate"] < base["rate"] and def_up["power_d"] > base["power_d"], (def_up, base)
    print(f"3. двор волхвов: атака {base['rate']:.0%} → {atk_up['rate']:.0%}; "
          f"оборона {def_up['rate']:.0%}: OK")


def test_sciences_work_for_their_side():
    base = _stats()
    atk_sci = _stats(atk_learned={"ratnoe", "druzhina", "konnoe"})
    def_sci = _stats(def_learned={"krepostnoe", "zasechnoe", "voinstvo"})
    assert atk_sci["power_a"] > base["power_a"] * 1.2, (atk_sci["power_a"], base["power_a"])
    assert def_sci["power_d"] > base["power_d"] * 1.4, (def_sci["power_d"], base["power_d"])
    assert atk_sci["rate"] > base["rate"], (atk_sci["rate"], base["rate"])
    assert def_sci["rate"] < base["rate"], (def_sci["rate"], base["rate"])
    print(f"4. науки: атака {base['rate']:.0%} → {atk_sci['rate']:.0%}; "
          f"оборона {def_sci['rate']:.0%}: OK")


def test_equal_modifiers_give_equal_measure_and_coin_flip():
    """Одинаковая рать и одинаковые усиления с обеих сторон — равный бой.

    Это и есть проверка симметрии: ни одна сторона не получает скрытого
    преимущества от того, что она нападает или обороняется.
    """
    same = _stats(atk_buffs={"health": 0.05}, def_buffs={"health": 0.05},
                  atk_banner=1.10, def_banner=1.10, atk_art=1.20, def_art=1.20)
    assert abs(same["power_a"] - same["power_d"]) < 1.0, (same["power_a"], same["power_d"])
    assert 0.35 <= same["rate"] <= 0.65, f"равный бой с равными усилениями должен быть жребием, а не {same['rate']:.0%}"
    assert abs(same["lost_a"] - same["lost_d"]) <= 0.03 * sum(MIRROR.values())

    # Асимметрия усилений должна давать перевес, а не «по умолчанию».
    atk_only = _stats(atk_art=1.40, atk_banner=1.20)
    def_only = _stats(def_art=1.40, def_banner=1.20)
    assert atk_only["rate"] > 0.65 and def_only["rate"] < 0.35, (atk_only["rate"], def_only["rate"])
    print(f"5. симметрия: мера {same['power_a']:.0f} = {same['power_d']:.0f}, побед {same['rate']:.0%}; "
          f"с усилением одной стороны {atk_only['rate']:.0%} / {def_only['rate']:.0%}: OK")


def test_all_battle_paths_pass_both_sides_modifiers():
    """Сторож на боевые пути: где бой PvP, там обе рати с усилениями.

    Раньше перехват и встреча передавали усиления только нападающему,
    а защитник входил в бой голым.
    """
    intercept = (ROOT / "game" / "intercept.py").read_text(encoding="utf-8")
    resolve = (ROOT / "game" / "resolve.py").read_text(encoding="utf-8")
    for token in ("def_learned=", "def_art_defense=_d_art", "def_banner_mult=_d_banner",
                  "atk_buffs=", "def_buffs="):
        assert token in intercept, f"перехват не передаёт усиление: {token}"
    assert "def_learned=await db.get_sciences(" in resolve, \
        "города и сбор не читают науки защитника"
    # Считаем по строкам, а не одной подстрокой: ветки в коде разнесены на
    # соседние строки, и признак — что усиления обеим сторонам переданы
    # в обеих ветках (поход и ратный сбор), а не порядок токенов в строке.
    assert resolve.count("atk_banner_mult=_a_banner[\"attack\"]") >= 2, \
        "не все боевые ветки применяют знамя атаки"
    assert resolve.count("def_banner_mult=_d_banner[\"defense\"]") >= 2, \
        "не все боевые ветки применяют знамя обороны"
    print("6. боевые пути: перехват, встреча, поход и сбор передают усиления обеим сторонам: OK")


test_artefacts_work_for_both_sides()
test_banners_work_for_both_sides()
test_volkhvy_work_for_both_sides()
test_sciences_work_for_their_side()
test_equal_modifiers_give_equal_measure_and_coin_flip()
test_all_battle_paths_pass_both_sides_modifiers()
test_sciences_health_helps_attack_too()
print("\nПроверки усилений и их симметрии пройдены.")
