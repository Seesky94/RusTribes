# -*- coding: utf-8 -*-
"""Дух рати в бою: отчего падает, отчего крепнет и чем это видно игроку.

Знамени рати у похода больше нет. Оно ничего не решало (сила упиралась в потолок
уже на 150 воинах: +0.02 духа за ход), а имя занимало у заработанных Знамён —
реликвий за подвиги. Вместо него в отчёте живёт дух рати, и здесь проверяется
каждое звено этой механики:

* знамени и его чисел нет ни в движке, ни в балансе, ни в отчётах;
* рать не падает духом «сама» — каждая убыль и прибавка записана в книгу причин,
  и сумма причин в точности равна тому, на сколько дух уехал за бой;
* ступень духа называет свою цену («зыбок» — это −10% удара), и цена эта
  совпадает с тем, как дух влияет на удар в самом движке;
* картина сечи объясняет убыль: «🪖 Дух рати — из-за чего»;
* доблести рати (обет наёмников, смятое крыло, стойкость под перевесом) видны
  в «Событиях боя» — раньше движок их считал, а отчёт о них молчал;
* витязь, крепящий дух, держит рать и виден в книге причин.
"""
import random
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import game.balance as bal
import game.battle as b
from game.heroes import MECHANIC_RULES, hero_flags

SIEGE_ATK = {"melee": 500, "cavalry": 120, "ranged": 200, "flying": 40,
             "mercenary": 30, "carrier": 200, "healer": 20, "caster": 8}
SIEGE_DEF = {"melee": 480, "cavalry": 110, "ranged": 180, "flying": 30,
             "carrier": 180, "healer": 18, "caster": 6}


def _battle(atk=None, deff=None, seed=11, **kw):
    random.seed(seed)
    return b.resolve_pvp(atk_combat=dict(atk or SIEGE_ATK), atk_support={},
                         def_army=dict(deff or SIEGE_DEF),
                         chastokol_level=kw.pop("chastokol", 3),
                         siege_train=bool(kw.pop("train", 0)),
                         march_kind=kw.pop("march_kind", "attack"), **kw)


def _both_texts(report):
    return (b.format_for_attacker(report, "Город", "Князь"),
            b.format_for_defender(report, "Город"))


def test_banner_is_gone():
    """Знамени рати нет ни в состоянии боя, ни в балансе, ни в отчётах."""
    state = b.BattleState()
    for field in ("banner_a", "banner_d", "banner_strength_a", "banner_strength_d",
                  "banner_lost_a", "banner_lost_d"):
        assert not hasattr(state, field), field
    assert not hasattr(b, "banner_bonus"), "движок всё ещё считает силу знамени"
    leftovers = [n for n in dir(bal) if n.startswith("BANNER_")]
    assert not leftovers, leftovers
    atk_txt, def_txt = _both_texts(_battle(seed=3, train=1))
    for text in (atk_txt, def_txt):
        assert "знамя" not in text.lower(), text
        assert "знамени" not in text.lower(), text
    print("1. Знамени рати нет ни в движке, ни в балансе, ни в отчёте: OK")


def test_ledger_keeps_honest_books():
    """Книга причин: каждая правка духа записана, выход за границы — нет."""
    state = b.BattleState()
    b._spend_morale(state, "a", -20, "losses")
    assert state.morale_a == bal.START_MORALE - 20
    assert state.morale_cause_a == {"losses": -20}, state.morale_cause_a
    b._spend_morale(state, "a", -1000, "volley")
    assert state.morale_a == 0, state.morale_a
    assert round(state.morale_cause_a["volley"]) == -60, state.morale_cause_a
    b._spend_morale(state, "a", 500, "heroism")
    assert state.morale_a == bal.MORALE_CAP, state.morale_a
    assert round(state.morale_cause_a["heroism"]) == 100, state.morale_cause_a
    # Порог держит рать, но не роняет её: это проверка на знак — раньше
    # «стена держит» умела опустить дух до порога вместо того, чтобы поднять.
    b._morale_floor(state, "a", b.HERO_MORALE_FLOOR, "hero")
    assert state.morale_a == bal.MORALE_CAP
    assert "hero" not in state.morale_cause_a
    state.morale_d = 4
    b._morale_floor(state, "d", b.HERO_MORALE_FLOOR, "hero")
    assert state.morale_d == b.HERO_MORALE_FLOOR, state.morale_d
    assert round(state.morale_cause_d["hero"]) == b.HERO_MORALE_FLOOR - 4
    print("2. Книга причин ведётся честно, пороги дух только поднимают: OK")


def test_books_match_the_battle():
    """Сумма причин равна тому, на сколько дух уехал за настоящий бой."""
    report = _battle(seed=7, train=1)
    state = report["battle_state"]
    for side in ("a", "d"):
        book = state["morale_cause_" + side]
        drift = state["morale_" + side] - bal.START_MORALE
        assert abs(sum(book.values()) - drift) < 1e-6, (side, book, drift)
        assert book, side
    print("3. Сумма причин сходится с убылью духа в живом бою: OK")


def test_steps_name_their_cost():
    """Ступень духа называет свою цену, и цена — та же, что в движке."""
    # Цена каждой ступени — ровно та, которую несёт рать с таким духом: считаем
    # её тем же способом, каким движок ослабляет удар, и сверяем с подписью.
    for border, _colour, word, _cost in b._MORALE_STEPS:
        meter = b._morale_meter(border)
        loss = round((1 - b._morale_damage_mult(border)) * 100)
        if loss:
            assert "удар −{}%".format(loss) in meter, (word, meter)
        else:
            assert "удар" not in meter, (word, meter)
    # Сильная рать цены не называет: у неё её и нет.
    for morale in (bal.MORALE_WEAK_LIMIT, bal.MORALE_CAP):
        assert "удар" not in b._morale_meter(morale), b._morale_meter(morale)
    # Пороги в движке строгие: ровно 45 — ещё в полную силу, а 44 — уже слабее.
    assert b._morale_damage_mult(bal.MORALE_WEAK_LIMIT) == 1.0
    assert b._morale_damage_mult(bal.MORALE_WEAK_LIMIT - 1) == 0.9
    rout = b._morale_meter(bal.RETREAT_MORALE)
    assert "бежит" in rout and "−20%" in rout, rout
    assert "бежит" not in b._morale_meter(bal.RETREAT_MORALE + 1), rout
    # Числа в отчёте и в метре — из одного места: разойдись они, игрок читал бы
    # «зыбок» рядом с полной силой удара.
    for name in ("MORALE_WEAK_LIMIT", "MORALE_BROKEN_LIMIT",
                 "MORALE_WEAK_DAMAGE", "MORALE_BROKEN_DAMAGE"):
        assert b.MORALE_CAP == bal.MORALE_CAP
        assert getattr(bal, name) == getattr(b, name), name
    print("4. Ступени духа называют цену, и она совпадает с движком: OK")


def test_report_explains_the_spirit():
    """В отчёте видно, чем дух рати подорван, и числа — из книги причин."""
    report = _battle(seed=5, train=1)
    state = report["battle_state"]
    atk_txt, def_txt = _both_texts(report)
    assert "🪖 Дух рати — из-за чего:" in atk_txt, atk_txt
    lines = [ln for ln in atk_txt.splitlines() if ln.startswith("   наш:")
             or ln.startswith("   вражеский:")]
    assert lines, atk_txt
    # Защитник читает то же самое своими словами: его строка — «наш».
    assert "🪖 Дух рати — из-за чего:" in def_txt, def_txt
    for line in lines:
        for number in re.findall(r"−\d+", line):
            assert int(number[1:]) >= b._MORALE_CAUSE_MIN, line
        for chunk in line.strip().split(": ", 1)[1].split(" · "):
            word = chunk.rsplit(" ", 1)[0]
            assert any(word in (own, foe) for _, own, foe in b._MORALE_CAUSES), chunk
    # Крупнейшая причина идёт первой: отчёт не должен прятать главное.
    for side, key in (("наш", "morale_cause_a"), ("вражеский", "morale_cause_d")):
        book = state[key]
        biggest = min(book.items(), key=lambda item: item[1])
        shown = [ln for ln in lines if ln.strip().startswith(side + ":")]
        if not shown:
            continue
        label = dict((k, m) for k, m, _ in b._MORALE_CAUSES)[biggest[0]]
        assert label in shown[0], (biggest, shown[0])
    print("5. Отчёт объясняет дух рати и берёт числа из книги причин: OK")


def test_deeds_are_visible():
    """Доблесть, что подняла дух, видна и в летописи, и в книге причин."""
    report = _battle(seed=9)
    book = report["battle_state"]["morale_cause_a"]
    assert book.get("mercenary", 0) > 0, book
    atk_txt, _ = _both_texts(report)
    assert "⚑ События боя:" in atk_txt, atk_txt
    deeds = [ln for ln in atk_txt.splitlines() if "исполнили свой обет" in ln]
    assert deeds, atk_txt
    assert re.match(r"   Ход \d+ · ", deeds[0]), deeds[0]
    # Строка доблести идёт в том же ходу, в каком её насчитал движок.
    turn = int(re.search(r"Ход (\d+)", deeds[0]).group(1))
    deeds_in_state = [r["hero_a"] for r in report["turns"] if r["turn"] == turn]
    assert any("исполнили свой обет" in text
               for texts in deeds_in_state for text in texts), deeds_in_state
    # И она же названа в книге причин — своим именем, а не словом «доблести».
    assert "обет наёмников" in atk_txt, atk_txt
    print("6. Доблести рати видны и в летописи, и в книге причин: OK")


def test_close_field_battle_goes_by_the_score():
    """Дух идёт за разменом боя, а счёт решает там, где размен ровен.

    Дух теряет тот, кому ход обходится дороже: под чужим перевесом чужой
    удар ложится на строй тяжелее, и рать уходит с поля раньше, чем её
    добьют — без всякого счёта потерь. А где силы равны, размен ровный,
    воля держится у обеих до последнего хода — и тогда поле берёт тот,
    кто сохранил больше строя. Это и есть обе половины правила.
    """
    # Первое: чужой перевес ломает волю — бой кончается сам, до срока.
    for ratio in (1.5, 2.0):
        for seed in range(4):
            random.seed(seed)
            combat, support = b.split_army({"melee": 600})
            report = b.resolve_pvp(combat, support, {"melee": int(600 * ratio)}, 0,
                                   march_kind="attack", field=True)
            assert not report["won"], (ratio, seed)
            assert not report.get("decided_by_score"), (ratio, seed)
            assert report["rounds"] < b.MAX_ROUNDS, (ratio, seed, report["rounds"])
            # Отчёт называет своё слово и ход, на котором воля пала.
            text = b.format_for_attacker(report, "Поле", "Князь")
            assert "наша рать дрогнула" in text, text
            assert "никто не сломил соперника" not in text, text
    # Второе: у равных ратей воля держится у обеих — и поле решает счёт потерь.
    for seed in range(6):
        random.seed(seed)
        combat, support = b.split_army({"melee": 600})
        report = b.resolve_pvp(combat, support, {"melee": 600}, 0,
                               march_kind="attack", field=True)
        assert report.get("decided_by_score"), seed
        assert report["rounds"] == b.MAX_ROUNDS, report["rounds"]
        text = b.format_for_attacker(report, "Поле", "Князь")
        assert "никто не сломил соперника" in text, text
        # У равных ратей счёт нередко сходится точь-в-точь — тогда отчёт говорит
        # о жребии, а не называет «хуже» рать с тем же уцелевшим строем.
        if report["keep_a"] == report["keep_d"]:
            assert "строй уцелел поровну" in text, text
        else:
            assert "счётом потерь: наш строй сохранён {}".format(
                "лучше" if report["won"] else "хуже") in text, text
        # И в такой развилке про перелом не говорят: бой решил не он.
        assert "наша рать дрогнула" not in text and "наш строй был прорван" not in text, text
    print("8. Перевес ломает волю, а у равных ратей исход решает счёт потерь: OK")


def test_battle_length_follows_the_exchange():
    """Бой кончают размен и перевес, а не одни и те же ходы.

    Раньше дух двигала своя убыль, а она у обоих одинакова: любой бой — что
    на 50 воинов, что на 3000 — кончался на 15-м ходу, как по часам. Теперь
    длину боя задаёт перевес: чем он больше, тем раньше у слабейшего падает
    воля. Проверка следит за обоими концами: у перевеса бой короче, а у равных
    ратей — до последнего хода.
    """
    def _rounds(ratio: float, seeds: int = 6) -> list:
        out = []
        for seed in range(seeds):
            random.seed(seed)
            combat, support = b.split_army({"melee": 600})
            report = b.resolve_pvp(combat, support, {"melee": int(600 * ratio)}, 0,
                                   march_kind="attack", field=True)
            out.append(report["rounds"])
        return out

    even = _rounds(1.0)
    strong = _rounds(3.0)
    assert min(even) == b.MAX_ROUNDS, even
    assert max(strong) < b.MAX_ROUNDS - 5, strong
    assert sum(strong) / len(strong) < sum(even) / len(even) - 10, (strong, even)
    print("9. Длина боя идёт за перевесом: у равных — до конца ходов, у ×3 — на шестом: OK")


def test_spirit_hero_holds_the_host():
    """Витязь, крепящий дух: его механика названа «Крепит дух» и он в книге."""
    flags = hero_flags([{"code": "zareslav", "dead": False, "wounded_until": 0}])
    assert flags == {"spirit"}, flags
    assert "banner" not in MECHANIC_RULES, "механика знамени осталась в справке"
    assert MECHANIC_RULES["spirit"][0] == "«Крепит дух»"
    assert not hero_flags([{"code": "zareslav", "dead": True, "wounded_until": 0}])
    state = b.BattleState()
    state.morale_a = 12
    b._morale_floor(state, "a", b.HERO_MORALE_FLOOR, "hero")
    assert state.morale_a == b.HERO_MORALE_FLOOR
    # И работу витязя видно в отчёте: книга причин говорит, что дух держал он.
    book = b.BattleState()
    book.morale_cause_a = {"losses": -30, "hero": 14}
    lines = b._morale_cause_lines({"battle_state": book.__dict__}, True)
    assert lines and "витязь крепит дух +14" in "\n".join(lines), lines
    # В живом бою механика названа в «условиях», а правила не пересказаны.
    report = _battle(seed=13, atk_hero_flags={"spirit"})
    atk_txt, _ = _both_texts(report)
    assert "«Крепит дух»" in atk_txt, atk_txt
    assert "не падает ниже" not in atk_txt, atk_txt
    # Пролом не рассказывается дважды: о нём говорит строка стены в «условиях»,
    # а из доблести берётся только дух — и он назван в книге причин.
    siege = _battle(seed=5, train=1)
    if (siege.get("wall") or {}).get("breached"):
        text, _ = _both_texts(siege)
        events = [ln for ln in text.splitlines() if ln.strip().startswith("Ход ")]
        assert not any("пролом" in ln.lower() for ln in events), events
        assert "пролом взят" in text, text
    print("7. Витязь, крепящий дух, держит рать и виден в отчёте: OK")


if __name__ == "__main__":
    test_banner_is_gone()
    test_ledger_keeps_honest_books()
    test_books_match_the_battle()
    test_steps_name_their_cost()
    test_report_explains_the_spirit()
    test_deeds_are_visible()
    test_spirit_hero_holds_the_host()
    test_close_field_battle_goes_by_the_score()
    test_battle_length_follows_the_exchange()
    print("\nДух рати в бою — проверки пройдены.")
