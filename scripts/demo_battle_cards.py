# -*- coding: utf-8 -*-
"""Как выглядят вести о бое: живые прогоны и готовые сообщения.

Гоняет по одному бою каждого рода — поле, вылазка, деблокада, перехват, грабёж,
приступ, валы, лагерь ватаги, ратный сбор, Архикурган, простые курганы и набег
ватаги на город — и показывает то, что игрок читает сразу (карточку боя обеим
сторонам, а у курганов и ватаг — их собственные вести). Полный отчёт живёт за
кнопкой «📜 Разбор боя»; здесь он показывается только с `--full`.

Запуск:  python scripts/demo_battle_cards.py [--full]
"""

import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

import config  # noqa: E402
from battle_text_audit import _battle, _loot_pending  # noqa: E402

from game.archkurgan import (ArchkurganState, apply_horde_losses,  # noqa: E402
                             generate_army_from_proportions, horde_size_for_power,
                             resolve_archkurgan_battle)
from game.battle import apply_wounds, battle_card, format_for_attacker, format_for_defender  # noqa: E402
from game.estates import attack_power  # noqa: E402
from game.kurgans import TIERS as KURGAN_TIERS  # noqa: E402
from game.kurgans import format_report as kurgan_report  # noqa: E402
from game.kurgans import resolve_expedition  # noqa: E402
from game import raids as raid_mod  # noqa: E402

CITY = "Коноха"
OWNER = "Авернон"

# Рати, из которых собраны сцены. Поддержка — тыл: целители, жрецы, обоз.
STROY = {"melee": 900, "cavalry": 300, "ranged": 500, "flying": 120, "mercenary": 60}
TIJL = {"healer": 120, "caster": 20, "carrier": 600}
GORST = {"melee": 12, "cavalry": 3, "ranged": 5}
# Рать, которой хватает на приступ города: перевес над обороной с запасом.
SILA = {"melee": 3000, "cavalry": 1000, "ranged": 1600, "flying": 400, "mercenary": 200}
SILA_TIJL = {"healer": 300, "caster": 40, "carrier": 1500}
OBORONA = {"melee": 800, "cavalry": 260, "ranged": 460, "flying": 90, "mercenary": 30,
           "healer": 100, "caster": 15, "carrier": 400}
ORDA_VATA = {"melee": 300, "ranged": 120}

# имя, боевые атакующего, тыл атакующего, защитники, доводы к движку
SCENES = [
    ("⚔ Встречный бой в поле — победили",
     STROY, dict(TIJL), dict(OBORONA), {"field": True, "place": (44, 44)}),
    ("⚔ Встречный бой в поле — отступили",
     GORST, {}, dict(OBORONA), {"field": True, "place": (12, 30)}),
    ("🗡 Вылазка из осаждённого города",
     STROY, dict(TIJL), dict(OBORONA), {"field": True, "march_kind": "sortie",
                                        "place": (44, 44)}),
    ("🛡 Деблокада: осаду сняли",
     STROY, dict(TIJL), dict(OBORONA), {"field": True, "march_kind": "relief",
                                        "place": (44, 44)}),
    ("🏹 Перехват чужой рати в пути",
     STROY, dict(TIJL), dict(OBORONA), {"field": True, "march_kind": "intercept",
                                        "place": (77, 15)}),
    # На деревню и за полоном идут с осадным обозом и против стены — как в игре.
    ("🪓 Грабёж: налёт на деревню",
     SILA, dict(SILA_TIJL), dict(OBORONA), {"march_kind": "rob",
                                            "siege_train": True, "chastokol_level": 2}),
    ("⛓ Поход за полоном",
     STROY, dict(TIJL), dict(GORST), {"march_kind": "slaves",
                                      "siege_train": True, "chastokol_level": 2}),
    ("🏰 Приступ: город взят",
     SILA, dict(SILA_TIJL), dict(OBORONA), {"march_kind": "siege", "siege_train": True,
                                            "chastokol_level": 3}),
    ("🛡 Приступ: отбились",
     GORST, {}, dict(OBORONA), {"march_kind": "siege", "siege_train": True,
                                "chastokol_level": 4}),
    ("🏰 Город на валах: стена держит",
     STROY, dict(TIJL), dict(OBORONA), {"march_kind": "siege", "siege_train": True,
                                        "chastokol_level": 8}),
    ("🏚 Город без защитников",
     STROY, dict(TIJL), {}, {"march_kind": "attack"}),
    ("⛺ Лагерь ватаги разорён",
     STROY, dict(TIJL), dict(ORDA_VATA), {"field": True, "march_kind": "camp",
                                          "place": (66, 20)}),
    ("⛺ Лагерь ватаги отбился",
     GORST, {}, dict(ORDA_VATA), {"field": True, "march_kind": "camp",
                                  "place": (66, 20)}),
    ("⚔ Ратный сбор на город",
     STROY, dict(TIJL), dict(OBORONA), {"march_kind": "rally", "siege_train": True,
                                        "chastokol_level": 3}),
    ("👥 Горстка на горстку",
     {"melee": 8, "cavalry": 2}, {"healer": 1}, {"melee": 8, "cavalry": 2},
     {"field": True, "place": (5, 5)}),
]


def _show(title, card_a, card_d, full_a=None, full_d=None, full=False):
    print("=" * 72)
    print(title)
    print("=" * 72)
    print("──── весть нападающему ────")
    print(card_a)
    print("──── весть защитнику ────")
    print(card_d)
    if full:
        print()
        print("──── разбор боя (нападающему) ────")
        print(full_a)
        print("──── разбор боя (защитнику) ────")
        print(full_d)
    print()


def show_kurgans() -> None:
    """Простые курганы: три тира — как их читает игрок после экспедиции.

    Курган бросает жребий, поэтому берём тот прогон, где видно сразу и добычу,
    и находку, и потери, — их и стоит вычитывать. К походам приписан тот же
    шаг, что делает тик: лекари отряда выхаживают часть потерь.
    """
    atryad = {"melee": 60, "cavalry": 20, "ranged": 30, "flying": 10,
              "carrier": 40, "healer": 12}
    for tier in KURGAN_TIERS:
        rep = None
        for seed in range(400):
            random.seed(seed)
            trial = resolve_expedition(tier, dict(atryad), kleti_level=8)
            if trial["resources"] and trial["losses"] and trial["artefact"]:
                rep = trial
                break
            if rep is None and trial["resources"] and trial["losses"]:
                rep = trial
        assert rep, "ни одного кургана с добычей и потерями — проверять нечего"
        final, saved = apply_wounds(rep.get("losses", {}), atryad)
        rep["losses"] = final
        if saved:
            rep["saved"] = saved
        print("=" * 72)
        print("⛏ Простой курган: {} (тир {})".format(tier.title, tier.tier))
        print("=" * 72)
        print("──── уведомление (короткая весть) ────")
        print(kurgan_report(rep, brief=True))
        print("──── «Вести»: полная весть ────")
        print(kurgan_report(rep))
        print()
    # Поход без добычи — своя повесть: нести её было некому.
    random.seed(3)
    empty = resolve_expedition(KURGAN_TIERS[0], dict(atryad), kleti_level=8)
    empty["resources"], empty["silver"], empty["artefact"] = {}, 0, None
    print("=" * 72)
    print("⛏ Простой курган: отряд ушёл без обоза (добычу унести нечем)")
    print("=" * 72)
    print("──── уведомление (короткая весть) ────")
    print(kurgan_report(empty, brief=True))
    print("──── «Вести»: полная весть ────")
    print(kurgan_report(empty))
    print()


def show_raid() -> None:
    """Набег ватаги на город: PvE-бой, где рать не уходит из города.

    Потери, лечение и разграбленное кладёт в отчёт `apply_raid_result` (он
    работает с базой), — здесь тот же расчёт повторяем на месте, чтобы весть
    была настоящей: доля от войска и доля казны по `troop_share`/`loot_share`.
    """
    garnizon = {"melee": 800, "ranged": 400, "cavalry": 150, "healer": 60}
    kazna = {"gold": 4200, "wood": 5200, "grain": 3100, "stone": 1800, "iron": 900}
    for title, power, defense in (("🔥 Набег ватаги: отбились у стен", 900, 3200),
                                  ("🔥 Набег ватаги: ватага прорвалась", 2600, 1400)):
        random.seed(11)
        rep = raid_mod.resolve_raid(power, defense)
        total = sum(garnizon.values())
        lost = int(round(total * rep["troop_share"]))
        slots = list(garnizon)
        losses, left = {}, lost
        for slot in slots:  # та же доля с каждого рода, что в apply_raid_result
            take = min(garnizon[slot], int(round(garnizon[slot] / total * lost)))
            if take:
                losses[slot] = take
                left -= take
        for slot in slots:
            if left <= 0:
                break
            if slot in losses:
                losses[slot] += 1
                left -= 1
        rep["losses"], rep["saved"] = apply_wounds(losses, garnizon)
        if not rep["saved"]:
            rep.pop("saved")
        rep["loot"] = ({k: int(v * rep["loot_share"]) for k, v in kazna.items()}
                       if not rep["won"] else {})
        print("=" * 72)
        print(title)
        print("=" * 72)
        print("──── уведомление (короткая весть) ────")
        print(raid_mod.format_raid(rep, CITY, brief=True))
        print("──── «Вести»: полная весть ────")
        print(raid_mod.format_raid(rep, CITY))
        print()


def main() -> None:
    full = "--full" in sys.argv
    for i, (title, atk, sup, deff, kw) in enumerate(SCENES):
        report = _battle(atk, sup, deff, kw, seed=2000 + i * 31)
        # Полон считает сам поход (game/resolve.py), а не движок сечи: подставляем,
        # чтобы строка была видна в готовом сообщении.
        if kw.get("march_kind") == "slaves":
            report["slaves"] = 96
            report["slave_gold"] = 96 * config.SLAVE_GOLD_PER
        pending = _loot_pending(report, kw)
        _show(title,
              battle_card(report, True, CITY, OWNER, loot_pending=pending),
              battle_card(report, False, CITY, loot_pending=pending),
              format_for_attacker(report, CITY, OWNER, loot_pending=pending),
              format_for_defender(report, CITY),
              full=full)

    # Архикурган: свой движок и своя весть, но карточка та же.
    army = {"melee": 4000, "ranged": 1200, "flying": 400, "healer": 200,
            "caster": 30, "carrier": 800}
    weak = {"arch_inf": 200, "arch_rid": 120, "arch_ber": 90}
    strong = generate_army_from_proportions(horde_size_for_power(90000))
    for title, remain in (("🐺 Архикурган: орду снесли", weak),
                          ("🐺 Архикурган: рать отступила", strong)):
        random.seed(7)
        state = ArchkurganState(arch_power=90000, escalation=1.0, remaining_army=remain)
        rep = resolve_archkurgan_battle(state, dict(army), attack_power(army))
        # Потери орды применяет sweeper — здесь повторяем его шаг, чтобы «сколько
        # орды осталось» было настоящим числом, а не украшением.
        state.remaining_army = apply_horde_losses(state.remaining_army, rep["losses_d"])
        card = battle_card(rep, True, "Архикурган", "орда") + "\n  👹 Орды осталось: {} воинов".format(
            sum(state.remaining_army.values()))
        # В игре у орды «разбор» — та же карточка плюс строки о ней, а не полный
        # отчёт: format_for_attacker на отчёте орды не звали (у него нет ни
        # расстановки, ни числа боевых родов), поэтому и здесь не зовём.
        _show(title, card, "(орде вестей не пишут)", full=False)

    show_kurgans()
    show_raid()


if __name__ == "__main__":
    main()
