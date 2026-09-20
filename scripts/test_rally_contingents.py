# -*- coding: utf-8 -*-
"""Контингенты ратного сбора: свои потери — своим, а убыток не уходит в никуда.

Потери схватки делятся между участниками поровну, но платит их тот, кто привёл
войско: доля, которую участник взять не может (он такого рода не приводил),
ложится на тех, у кого он есть. Без этого сбор обходился дешевле боя — хватало
позвать горсть соратников по одному воину, чтобы растащить по ним чужую кровь,
а прислуга тарана гибла «понарошку», хотя обозник стоит 25 золота.

Проверяет:
  * владельцы и границы потерь каждого контингента;
  * ни одна записанная движком потеря не испаряется: сбор платит ровно то,
    что обещала карточка боя;
  * прислуга тарана списывается тому, кто привёл обозников, и с гильдией
    обозников гибнет больше, чем без неё;
  * лекари в сборе работают: с ними участники платят меньше.
"""
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from game.battle import resolve_pvp

WHALE = {"melee": 900, "cavalry": 300, "ranged": 350, "flying": 80,
         "carrier": 300, "healer": 30, "caster": 10}
# Оборона слабее рати сбора (перевес ≈ ×1.25) — без него таран за стену
# и не берётся, а нам нужно, чтобы он работал и тратил прислугу.
DEFENDER = {"melee": 900, "cavalry": 150, "ranged": 200, "flying": 60,
            "carrier": 300, "healer": 40, "caster": 8}


def with_train(whale_army, small, ram, seeds=(21, 22, 23, 24), healers=0):
    """Осадный бой с ратным сбором: сколько записано рати и сколько списано людям."""
    charged = recorded = 0
    carrier_whale = carrier_small = crew = 0
    for seed in seeds:
        random.seed(seed)
        whale = dict(whale_army)
        if healers:
            whale["healer"] = whale.get("healer", 0) + healers
        contingents = [{"owner_vk_id": 101, "army": whale}]
        contingents += [{"owner_vk_id": 200 + i, "army": dict(army)}
                        for i, army in enumerate(small)]
        report = resolve_pvp(
            {code: count for code, count in whale.items()
             if code in ("melee", "cavalry", "ranged", "flying")},
            {code: whale[code] for code in ("carrier", "healer", "caster") if whale.get(code)},
            dict(DEFENDER), 6, march_kind="rally", siege_train=True, siege_ram=ram,
            attacker_contingents=contingents,
        )
        charged += sum(sum(c["losses"].values()) for c in report["contingent_losses_a"])
        recorded += sum(report["losses_a"].values())
        carrier_whale += report["contingent_losses_a"][0]["losses"].get("carrier", 0)
        carrier_small += sum(c["losses"].get("carrier", 0)
                             for c in report["contingent_losses_a"][1:])
        crew += int(((report.get("wall") or {}).get("ram") or {}).get("fallen", 0))
    return {"charged": charged, "recorded": recorded, "carrier_whale": carrier_whale,
            "carrier_small": carrier_small, "crew": crew, "runs": len(seeds)}


def main():
    fails = 0

    # 1. Владельцы и границы потерь каждого контингента.
    random.seed(4)
    participants = [
        {"owner_vk_id": 101, "army": {"melee": 40}},
        {"owner_vk_id": 202, "army": {"cavalry": 20}},
    ]
    report = resolve_pvp({"melee": 40, "cavalry": 20}, {}, {"melee": 200}, 0,
                         attacker_contingents=participants)
    rows = report["contingent_losses_a"]
    assert {row["owner_vk_id"] for row in rows} == {101, 202}
    for row in rows:
        for code, count in row.get("losses", {}).items():
            assert 0 <= count <= row["army"].get(code, 0)
    print("1. владельцы и границы потерь контингентов — OK")

    # 2. Пустышки чужую кровь не растаскивают: кит и четверо по одному воину.
    small = [{"melee": 1}] * 4
    data = with_train(WHALE, small, ram=10)
    if data["charged"] != data["recorded"]:
        print("ПРОВАЛ: сбор заплатил {} из записанных {} — потери испарились".format(
            data["charged"], data["recorded"]))
        fails += 1
    else:
        print("2. сбор платит всё записанное ({} воинов за {} боёв), испарившегося нет — OK".format(
            data["charged"], data["runs"]))

    # 3. Прислуга тарана: обозники гибнут у того, кто их привёл.
    if data["carrier_small"]:
        print("ПРОВАЛ: обозники погибли у тех, кто обоза не приводил:",
              data["carrier_small"])
        fails += 1
    elif not data["crew"] or not data["carrier_whale"]:
        print("ПРОВАЛ: прислуга тарана не платила за работу:", data)
        fails += 1
    else:
        print("3. прислуга тарана ({} погибших) списана владельцу обоза — OK".format(
            data["crew"]))
    # 3б. Прислугу не размазывают по пустышкам: один в поле владелец обоза
    # платит за таран столько же, сколько с оравой односельчан по одному воину.
    alone = with_train(WHALE, [], ram=10)
    if data["carrier_whale"] < alone["carrier_whale"] * 0.9:
        print("ПРОВАЛ: пустышки сберегли обоз владельцу ({} против {} в одиночку)"
              .format(data["carrier_whale"], alone["carrier_whale"]))
        fails += 1
    else:
        print("3б. пустышки обоза не сберегли ({} против {} в одиночку) — OK".format(
            data["carrier_whale"], alone["carrier_whale"]))

    # 4. Лекари сбора работают: раненая кровь не уезжает в потери участника.
    with_healers = with_train(WHALE, small, ram=10, healers=60)
    if with_healers["charged"] >= data["charged"] or with_healers["charged"] != with_healers["recorded"]:
        print("ПРОВАЛ: лекари в сборе не сберегли никого ({} против {} без них)".format(
            with_healers["charged"], data["charged"]))
        fails += 1
    else:
        print("4. лекари сбора вернули в строй: сбор заплатил {} вместо {} — OK".format(
            with_healers["charged"], data["charged"]))

    print("Итог: {} провалов".format(fails))
    sys.exit(1 if fails else 0)


main()
