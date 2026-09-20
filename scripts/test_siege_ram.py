# -*- coding: utf-8 -*-
"""Таран Осадной гильдии: лестница уровней, прислуга и правило перевеса.

Таран — не род войск и не предмет: он усиливает работу осадного обоза и потому
ходит только с ним. Проверки стерегут три обещания движка:

1. гильдии нет — всё как было: множитель ровно 1.0, баланс осады не сдвинут;
2. равные рати город не берут ни с каким тараном — правило перевеса он не
   отменяет (без этого низкую стену брали бы «по инструменту»);
3. стена VI ур. при перевесе ×1.5 открывается гильдией III уровня, а стена
   X ур. при ×2.0 — только гильдией IX–X: верхние стены берут не числом,
   а осадным умением.

Плюс прислуга: тарану нужно 50 обозников, запасные встают на место убитых,
а гибель расчёта — настоящие потери рати.

Перевес, с которого таран катят, считается по боевой мощи ратей, а не по счёту
воинов: масса дешёвой пехоты числом больше, но мощи у неё меньше — и она
остаётся под стеной, а рать поменьше, но с конницей и птицами, стену берёт.
"""
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from game import battle
from game.balance import SIEGE_RAM_EDGE
from game.battle import _combat_count, _ram_edge, resolve_pvp, split_army
from game.military import MARCH_TYPES
from game.estates import attack_measure
from game.raids import defense_power
from game.ram import ram_battle_note, ram_mult, ram_parts, ram_share, ram_work
from game.wall import wall_defense_mult

MIRROR = {"melee": 400, "ranged": 150, "cavalry": 120, "flying": 40, "carrier": 200,
          "healer": 20, "caster": 10}
SAMPLES = 40


def _fight(atk, wall, seed, **kw):
    random.seed(seed)
    combat, support = split_army(dict(atk))
    return resolve_pvp(combat, support, dict(MIRROR), wall,
                       march_kind=kw.pop("march_kind", "attack"),
                       siege_train=kw.pop("siege_train", True),
                       siege_ram=kw.pop("siege_ram", 0))


def _stats(scale, wall, ram, **kw):
    """Доля побед и средний ход пролома по прогонам — зеркальные рати."""
    atk = {code: int(count * scale) for code, count in MIRROR.items()}
    wins = 0
    breach = []
    for seed in range(SAMPLES):
        report = _fight(atk, wall, seed, siege_ram=ram, **kw)
        wins += 1 if report["won"] else 0
        found = (report.get("wall") or {}).get("breach_round")
        if found:
            breach.append(found)
    return wins / SAMPLES, (sum(breach) / len(breach) if breach else None)


def test_ladder_is_off_without_the_guild():
    """Гильдии нет — тарана нет: множитель ровно 1.0, как до этой механики."""
    assert ram_mult(0) == 1.0 and ram_work(0) == 0.0
    assert ram_mult(1) == 1.35, ram_mult(1)
    assert ram_mult(10) == 3.15, ram_mult(10)
    steps = [ram_mult(level) for level in range(1, 11)]
    assert all(b > a for a, b in zip(steps, steps[1:])), steps
    # Неполный расчёт бьёт слабее: пятая часть прислуги — почти никакого тарана.
    assert ram_mult(10, 0.2) < ram_mult(5), (ram_mult(10, 0.2), ram_mult(5))
    assert len(ram_parts(4)) == 2 and "удар тарана" in ram_parts(4)[0]
    assert ram_share(50) == 1.0 and ram_share(25) == 0.5 and ram_share(0) == 0.0
    print("1. лестница тарана: ур.0 = ×1.00 (как было) · ур.3 = ×{:.2f} · ур.10 = ×{:.2f}: OK".format(
        ram_mult(3), ram_mult(10)))


def test_equal_forces_leave_the_city_alone():
    """Равные рати: город со стеной не взят ни с каким тараном."""
    for wall in (4, 6):
        for ram in (5, 10):
            rate, breach = _stats(1.0, wall, ram)
            assert rate == 0 and breach is None, (wall, ram, rate, breach)
    # Низкая стена: таран ничего не меняет — как без гильдии, так и с ней.
    plain, _ = _stats(1.0, 2, 0)
    with_ram, _ = _stats(1.0, 2, 10)
    assert abs(with_ram - plain) <= 0.05, (plain, with_ram)
    print("2. равенство сил: стены 4 и 6 не взяты ни с ур.5, ни с ур.10; "
          "низкая стена как была ({:.0%}): OK".format(plain))


def test_guild_opens_a_mid_wall():
    """Стена VI ур. при перевесе ×1.5: без гильдии не взять, с III уровня — взять."""
    without, _ = _stats(1.5, 6, 0)
    assert without == 0, without
    late, late_round = _stats(1.5, 6, 1)
    assert late == 0 and late_round is None or late_round > 15, late_round
    with_guild, round_no = _stats(1.5, 6, 3)
    assert with_guild == 1 and round_no < 15, (with_guild, round_no)
    top, top_round = _stats(1.5, 6, 10)
    assert top_round < round_no, (top_round, round_no)
    print("3. стена ур.6 при ×1.5: без гильдии 0%, с ур.3 — все {:.0%} (пролом на {:.1f}-м), "
          "с ур.10 — на {:.1f}-м ходу: OK".format(with_guild, round_no, top_round))


def test_top_wall_asks_for_the_top_guild():
    """Стена X ур. при ×2.0: её открывает только гильдия IX–X уровня."""
    without, _ = _stats(2.0, 10, 0)
    mid, _ = _stats(2.0, 10, 5)
    assert without == 0 and mid == 0, (without, mid)
    top, round_no = _stats(2.0, 10, 10)
    assert top == 1 and round_no, (top, round_no)
    print("4. стена ур.10 при ×2.0: без гильдии и с ур.5 — не взять; с ур.10 — все {:.0%} "
          "(пролом на {:.0f}-м): OK".format(top, round_no))


def test_ram_rides_only_with_the_train():
    """Движок: без обоза тарана нет вовсе — обоз и таран идут одной статьёй.

    Какой поход снаряд возит, решает `game/military.py` (снаряд — базовая
    механика «Похода»), движок же смотрит только на wall["train"], и
    перечень видов здесь взят живой из `MARCH_TYPES`, чтобы проба не
    разошлась с игрой.
    """
    atk = {code: int(count * 1.5) for code, count in MIRROR.items()}
    for kind, mt in MARCH_TYPES.items():
        report = _fight(atk, 6, 0, march_kind=kind, siege_train=bool(mt.siege_train),
                        siege_ram=10)
        wall = report.get("wall") or {}
        assert bool(wall.get("ram")) is bool(mt.siege_train), (kind, wall.get("ram"))
    no_train = _fight(atk, 6, 0, march_kind="attack", siege_train=False, siege_ram=10)
    assert not ((no_train.get("wall") or {}).get("ram")) , no_train.get("wall")
    print("5. таран ходит только с обозом: у «Похода» и сбора он есть, у грабежа,"
          " рабов и налёта — нет: OK")


def test_crew_men_are_the_ram():
    """Прислуга тарана — обозники: мало их — удар слабее, гибнут — это потери рати."""
    scale = 1.5
    few = {code: int(count * scale) for code, count in MIRROR.items()}
    few["carrier"] = 20
    report = _fight(few, 6, 0, siege_ram=10)
    ram = (report.get("wall") or {}).get("ram") or {}
    assert ram.get("used") and ram["share"] < 1.0, ram
    assert ram["fallen"] > 0 and report["losses_a"].get("carrier") == ram["fallen"], (
        ram, report["losses_a"].get("carrier"))
    thin_share, thin_fallen = ram["share"], ram["fallen"]
    # Без обозников таскать и бить некому — таран не работает вовсе.
    none = {code: int(count * scale) for code, count in MIRROR.items()}
    none["carrier"] = 0
    report = _fight(none, 6, 0, siege_ram=10)
    ram = (report.get("wall") or {}).get("ram") or {}
    assert ram and not ram.get("used") and ram["share"] == 0.0, ram
    assert report["losses_a"].get("carrier") in (None, 0), report["losses_a"]
    # Запасные обозники держат удар в полную силу: расчёт не редеет.
    many = {code: int(count * scale) for code, count in MIRROR.items()}
    many["carrier"] = 600
    report = _fight(many, 6, 0, siege_ram=10)
    ram = (report.get("wall") or {}).get("ram") or {}
    assert ram["share"] == 1.0 and ram["left"] > 500, ram
    print("6. прислуга: 20 обозников — расчёт {:.0%}, все {} погибших в потерях; "
          "без обозников таран молчит; 600 обозников — удар в полную силу: OK".format(
              thin_share, thin_fallen))


# Перевес по мощи: рать, которая числом больше, а мощи меньше, и обратный случай.
MASS = {"melee": 1215, "carrier": 300}
HEAVY = {"melee": 200, "cavalry": 400, "flying": 300, "carrier": 300,
         "healer": 20, "caster": 10}
ELITE = {"melee": 400, "cavalry": 350, "flying": 200, "carrier": 300}
SPEAR = {"melee": 1000, "carrier": 300, "healer": 20, "caster": 10}


def _siege_ratio(atk, deff, wall):
    """Перевес ратей так, как его видит движок: по живой мощи, без множителя стены."""
    combat_a, _ = split_army(dict(atk))
    combat_d, _ = split_army(dict(deff))
    power_d = defense_power(combat_d, wall) / wall_defense_mult(wall)
    return _ram_edge(combat_a, combat_d, attack_measure(combat_a),
                     power_d, combat_a, combat_d)


def _count_ratio(a, d, atk_power, def_power, initial_a, initial_d):
    """Старая мера: перевес по счёту живых воинов — для сравнения «до/после»."""
    return _combat_count(a) / max(1, _combat_count(d))


def _siege_run(atk, deff, wall, guild, rule=None, samples=25):
    """Победы, проломы и брался ли таран в дело — по прогонам зеркальных сидов."""
    wins = breaches = ram_used = 0
    rounds = []
    for seed in range(samples):
        random.seed(seed)
        combat, support = split_army(dict(atk))
        was = battle._ram_edge
        if rule is not None:
            battle._ram_edge = rule
        try:
            report = resolve_pvp(combat, support, dict(deff), wall, march_kind="attack",
                                 siege_train=True, siege_ram=guild)
        finally:
            battle._ram_edge = was
        wall_state = report.get("wall") or {}
        wins += 1 if report["won"] else 0
        ram_used += 1 if (wall_state.get("ram") or {}).get("used") else 0
        found = wall_state.get("breach_round")
        if found:
            breaches += 1
            rounds.append(found)
    return {"win": wins / samples, "breach": breaches / samples, "ram": ram_used / samples,
            "round": (sum(rounds) / len(rounds) if rounds else None)}


def test_the_edge_counts_power_not_men():
    """Перевес, с которого катят таран, — по боевой мощи ратей, а не по счёту.

    Пехота числом (воинов ×1.35, мощи ×0.95) тарана не получает и стену не
    берёт, хотя по счёту воинов перевес у неё был; рать поменьше (воинов ×0.95,
    мощи ×1.24) таран получает, хотя по счёту ей бы отказали. Равенство сил
    остаётся ниже порога — город не берут.
    """
    masses, elites = _siege_ratio(MASS, HEAVY, 6), _siege_ratio(ELITE, SPEAR, 6)
    mirror = _siege_ratio(MIRROR, MIRROR, 6)
    men_mass = _combat_count(MASS) / _combat_count(HEAVY)
    men_elite = _combat_count(ELITE) / _combat_count(SPEAR)
    assert men_mass >= SIEGE_RAM_EDGE and masses < SIEGE_RAM_EDGE, (men_mass, masses)
    assert men_elite < 1 and elites >= SIEGE_RAM_EDGE, (men_elite, elites)
    assert abs(mirror - 1.0) < 0.02 and mirror < SIEGE_RAM_EDGE, mirror
    print("7. перевес по мощи: пехота числом воинов ×{:.2f} — мощи ×{:.2f} (таран не катят), "
          "рать умением воинов ×{:.2f} — мощи ×{:.2f} (таран катят), "
          "равенство ×{:.2f}: OK".format(men_mass, masses, men_elite, elites, mirror))

    # Стену VI ур. пехота числом больше не берёт: таран ей теперь не даётся,
    # а без него сапа её не осилит — а по счёту воинов она брала все 25 из 25.
    old = _siege_run(MASS, HEAVY, 6, 4, rule=_count_ratio)
    now = _siege_run(MASS, HEAVY, 6, 4)
    assert old["ram"] == 1 and old["breach"] == 1 and old["win"] == 1, old
    assert now["ram"] == 0 and now["breach"] == 0 and now["win"] == 0, now
    print("8. пехота числом у стены VI ур.: по счёту воинов брала все 25 из 25 "
          "(пролом на {:.0f}-м), по мощи — ни одного раза, таран в дело не шёл: OK".format(
              old["round"]))

    # Умением — таран идёт в дело там, где по счёту его не давали, и стена II ур.
    # падает заметно раньше: перевес в мощи у рати есть, по головам — нет.
    old = _siege_run(ELITE, SPEAR, 2, 4, rule=_count_ratio)
    now = _siege_run(ELITE, SPEAR, 2, 4)
    assert old["ram"] == 0 and now["ram"] == 1, (old, now)
    assert now["round"] < old["round"] - 2, (old["round"], now["round"])
    print("9. рать умением у стены II ур.: по счёту воинов тарана не было "
          "(пролом на {:.0f}-м), по мощи — во всех прогонах (на {:.0f}-м): OK".format(
              old["round"], now["round"]))


def test_report_says_what_happened():
    """Строка о таране говорит, что вышло: бил, бил вполсилы, встал, простоял."""
    assert ram_battle_note(None) is None and ram_battle_note({"level": 0}) is None
    assert ram_battle_note({"level": 3, "used": True, "share": 1.0}) == "🐏 таран бьёт в стену"
    assert "вполсилы" in ram_battle_note({"level": 3, "used": True, "share": 0.6})
    assert "выбит" in ram_battle_note({"level": 3, "used": True, "share": 0.1})
    assert "простоял" in ram_battle_note({"level": 3, "used": False})
    print("10. строка о таране: бьёт · вполсилы · встал · простоял без дела: OK")


test_ladder_is_off_without_the_guild()
test_equal_forces_leave_the_city_alone()
test_guild_opens_a_mid_wall()
test_top_wall_asks_for_the_top_guild()
test_ram_rides_only_with_the_train()
test_crew_men_are_the_ram()
test_the_edge_counts_power_not_men()
test_report_says_what_happened()
print("\nПроверки тарана Осадной гильдии пройдены.")
