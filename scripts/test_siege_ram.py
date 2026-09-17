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
"""
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from game.battle import resolve_pvp, split_army
from game.ram import ram_battle_note, ram_mult, ram_parts, ram_share, ram_work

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
    """Таран идёт с осадным обозом: в набеге и грабеже его в бою нет."""
    atk = {code: int(count * 1.5) for code, count in MIRROR.items()}
    for kind, train, expected in (("attack", False, False), ("rob", False, False),
                                  ("attack", True, True), ("siege", True, True)):
        report = _fight(atk, 6, 0, march_kind=kind, siege_train=train, siege_ram=10)
        wall = report.get("wall") or {}
        assert bool(wall.get("ram")) is expected, (kind, train, wall.get("ram"))
    print("5. таран ходит с обозом: обычный поход и грабёж — нет, осада и поход с обозом — да: OK")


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


def test_report_says_what_happened():
    """Строка о таране говорит, что вышло: бил, бил вполсилы, встал, простоял."""
    assert ram_battle_note(None) is None and ram_battle_note({"level": 0}) is None
    assert ram_battle_note({"level": 3, "used": True, "share": 1.0}) == "🐏 таран бьёт в стену"
    assert "вполсилы" in ram_battle_note({"level": 3, "used": True, "share": 0.6})
    assert "выбит" in ram_battle_note({"level": 3, "used": True, "share": 0.1})
    assert "простоял" in ram_battle_note({"level": 3, "used": False})
    print("7. строка о таране: бьёт · вполсилы · встал · простоял без дела: OK")


test_ladder_is_off_without_the_guild()
test_equal_forces_leave_the_city_alone()
test_guild_opens_a_mid_wall()
test_top_wall_asks_for_the_top_guild()
test_ram_rides_only_with_the_train()
test_crew_men_are_the_ram()
test_report_says_what_happened()
print("\nПроверки тарана Осадной гильдии пройдены.")
