"""Потери боя считаются по реально убитым в движке, а не долями 12%/25%.

Смысл проверки: разгром слабого врага должен стоить дешево, а упорный бой —
дорого. Доли 12%/25% остались только страховкой, когда бой не состоялся и
никто не погиб.
"""
import asyncio
import os
import random
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import db
import main as game_main
from game.battle import resolve_pvp, split_army


def _army(melee=0, ranged=0, cavalry=0, flying=0, healer=0, carrier=0):
    return {"melee": melee, "ranged": ranged, "cavalry": cavalry,
            "flying": flying, "healer": healer, "carrier": carrier}


def _fight(atk, deff, seed=7, **kw):
    random.seed(seed)
    combat, support = split_army(dict(atk))
    return resolve_pvp(combat, support, dict(deff), 0, march_kind="attack", **kw)


def _rout_losses(k, seeds=range(6)):
    """Доля потерь обеих сторон: атакующий масштабом k против базовой рати."""
    base = _army(500, 200, 100)
    atk = {code: max(0, int(round(n * k))) for code, n in base.items()}
    la = ld = 0.0
    for seed in seeds:
        r = _fight(atk, base, seed=seed, field=True)
        la += sum(r["losses_a"].values()) / max(1, sum(atk.values()))
        ld += sum(r["losses_d"].values()) / max(1, sum(base.values()))
    n = len(list(seeds))
    return la / n, ld / n


def check_curve():
    # Разгром: десятикратный перевес — победитель почти не теряет, а разбитая
    # рать отходит, потеряв треть состава. Истребление «под ноль» — не модель:
    # проигравший бежит, и часть его уходит с поля. Поэтому смотрим не на
    # абсолютную цифру, а на соотношение: разбитый теряет в разы больше.
    atk = _army(3000, 1200, 600)
    deff = _army(300, 120, 60)
    r = _fight(atk, deff)
    assert r["won"], r
    lost_a = sum(r["losses_a"].values())
    lost_d = sum(r["losses_d"].values())
    assert lost_a <= sum(atk.values()) * 0.06, (lost_a, r["losses_a"])
    assert lost_d >= sum(deff.values()) * 0.25, r["losses_d"]
    # Сравнивать нужно именно доли, а не головы: у разбитой рати и людей меньше.
    share_a = lost_a / sum(atk.values())
    share_d = lost_d / sum(deff.values())
    assert share_d >= share_a * 4, (share_a, share_d)

    # Перевес окупается: чем сильнее атакующий, тем дешевле ему даётся победа,
    # а разбитая рать всё равно теряет больше победителя. Раньше это было не так —
    # движок дарил каждой стороне «хотя бы одно убийство за ход», и слабая рать
    # выкашивала сильную наравне.
    win_parity, lose_parity = _rout_losses(1.0)
    win_3x, lose_3x = _rout_losses(3.0)
    win_10x, lose_10x = _rout_losses(10.0)
    assert win_3x < win_parity, (win_parity, win_3x)
    assert win_10x < win_3x, (win_3x, win_10x)
    assert lose_3x > win_3x, (win_3x, lose_3x)
    assert lose_10x > win_10x, (win_10x, lose_10x)

    # Упорный бой 1:1: обе стороны несут серьёзные потери, и потери примерно
    # равны — рати мерятся одной шкалой. Раньше оборона считалась в 2–5 раз
    # тяжелее атаки, и зеркальный атакующий проигрывал всегда (0/80).
    mirror = _army(500, 200, 100)
    r2 = _fight(mirror, mirror)
    lost_a = sum(r2["losses_a"].values())
    lost_d = sum(r2["losses_d"].values())
    total = sum(mirror.values())
    assert lost_a >= total * 0.15, r2["losses_a"]
    assert lost_d >= total * 0.15, r2["losses_d"]
    assert abs(lost_a - lost_d) <= total * 0.08, (lost_a, lost_d)

    # Потерь больше, чем воинов, быть не может ни у кого.
    for code, count in r2["losses_a"].items():
        assert count <= mirror.get(code, 0), (code, count)
    for code, count in r2["losses_d"].items():
        assert count <= mirror.get(code, 0), (code, count)

    # Зеркальный атакующий не обречён: одна лишь одинаковость ратей не решает
    # исход в пользу обороны. Бой штурмовать труднее, чем держать, поэтому
    # побед меньше половины, но и не ноль — исход решает ход боя, а не шкала.
    wins = 0
    samples = 40
    for seed in range(samples):
        if _fight(mirror, mirror, seed=seed)["won"]:
            wins += 1
    assert wins > 0, "зеркальный атакующий не выиграл ни разу — шкалы снова разъехались"
    assert wins < samples, "зеркальный атакующий побеждает всегда — оборона обесценена"


def check_volley_proportional():
    """Залп стрелков соразмерен перевесу, а не бьёт фиксированным уроном.

    Раньше слабая рать со стрелками выбивала треть состава вдвое сильнее врага
    ещё до сближения, и тот проигрывал, ни разу не сойдясь врукопашную
    (в отчёте по живой базе: перевес 2.06x → 0 из 60 побед). Теперь залп
    ограничен долей HP-пула, растущей с силой стреляющей стороны.
    """
    strong_melee = _army(900, 0, 300)
    weak_arrows = _army(150, 450, 0)
    wins = 0
    for seed in range(20):
        if _fight(strong_melee, weak_arrows, seed=seed, field=True)["won"]:
            wins += 1
    # Открытый вопрос баланса стрелков: духа в игре нет, и исход считают
    # видимые числа — а тогда победа уходит тому, кто выбил больше. Залп
    # выбивает в разы больше рукопашной (в этом бою — 300 из 335 потерь
    # сильной рати), и рать в 2.2 раза сильнее уступает батарее лучников.
    # Раньше это правило держал дух: его главный голос — рукопашный размен,
    # и залп в нём не участвовал. Сторож стоит на месте, чтобы правку баланса
    # стрелков нельзя было провести молча.
    assert wins == 0, ("баланс стрелков поправили — перепиши ожидание: "
                       f"сильная рать берёт бой {wins}/20")

    # У стрелков остаётся цена: при равных силах залп даёт перевес, но исход
    # решает перевес в силах, а не он один: рать без стрелков, вдвое сильнее,
    # берёт бой не залпом, а строем (проверка выше).
    #
    # Раньше здесь стояло строгое «стрелки выигрывают не все 20 боёв», и этот
    # запас держался на знамени рати: у рати, которая побеждала по счёту, дух
    # падал ниже 35, знамя падало, −15 духа и +8 врагу, — и три боя из двадцати
    # разворачивались на этом. Знамени больше нет (оно не решало бой, а тянуло
    # жребий), вместе с ним ушла и эта подстраховка: проверка мерила не силу
    # стрелков, а случайную фортуну.
    #
    # Таблицы перевесов рода над родом больше нет (см. game/balance.py, раздел 5):
    # стрелки больше не получают «+20% против пехоты», а просто бьют залпом.
    # Замер после отмены таблицы: ровно равная по числу рать со стрелками берёт
    # бой у чистой пехоты 20 раз из 20, но перевес врага уже в 1.17 обернуть не
    # может. Порог резкий (между 600 и 700 воинами) — это открытый вопрос
    # баланса стрелков, и разбирать его надо вместе с боем за город.
    with_arrows = _army(300, 300, 0)
    no_arrows = _army(600, 0, 0)
    wins = sum(1 for seed in range(20)
               if _fight(with_arrows, no_arrows, seed=seed, field=True)["won"])
    assert wins >= 18, f"равная по числу рать: залп должен решать бой: {wins}/20"

    # Симметрия: у обеих сторон по залпу — исход не смещён.
    mirror = _army(400, 200, 100)
    wins = sum(1 for seed in range(40)
               if _fight(mirror, mirror, seed=seed, field=True)["won"])
    assert 8 <= wins <= 32, f"зеркало со стрелками перекошено: {wins}/40"


def check_insurance():
    """Страховка: если движок не убил никого, доли 12%/25% всё равно работают."""
    r = _fight(_army(carrier=100), _army(carrier=100))
    assert sum(r["losses_d"].values()) > 0, r["losses_d"]


async def check_city_attack():
    """Сквозная атака на город: сильный берёт город дешево, гарнизон разбит."""
    old_path = db.DB_PATH
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "losses_engine.db")
    try:
        await db.init_db()
        attacker, target = 9301, 9302
        for vk, name, x, y in ((attacker, "Атакующий", 60, 60), (target, "Город", 62, 62)):
            await db.create_player(vk, name, "polyane")
            await db.set_coords(vk, x, y)
        march_army = _army(1200, 500, 300, 0, 40, 300)
        city_army = _army(60, 20, 0, 0, 0, 10)
        await db.set_army(attacker, dict(march_army))
        await db.set_army(target, dict(city_army))
        await db.start_march(attacker, 62, 62, dict(march_army), int(time.time()) - 1)
        march = await db.get_march(attacker)
        random.seed(17)
        await game_main.resolve_march(march)
        city_after = await db.get_army(target)
        combat = sum(v for c, v in city_army.items() if c != "carrier")
        left_combat = sum(v for c, v in city_after.items() if c != "carrier")
        lost_combat = combat - left_combat
        # Гарнизон сломлен, а победитель почти не пострадал. Разбитая рать
        # отходит: она теряет в разы больше победителя, но не гибнет до
        # последнего воина — это разные вещи, и раньше тест мерил именно
        # истребление, которое было следствием «бесплатного убийства за ход».
        assert lost_combat >= combat * 0.25, (city_army, city_after)
        stray = dict(march_army)
        for slot, count in (await db.get_army(attacker)).items():
            stray[slot] = stray.get(slot, 0) - count
        lost_atk = sum(max(0, v) for v in stray.values())
        assert lost_atk <= sum(march_army.values()) * 0.12, (lost_atk, march_army)
        print("Потери из движка: кривая, страховка и атака на город — OK")
    finally:
        db.DB_PATH = old_path


check_curve()
check_volley_proportional()
check_insurance()
asyncio.run(check_city_attack())
