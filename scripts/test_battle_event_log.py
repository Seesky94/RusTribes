# -*- coding: utf-8 -*-
"""Строгий отчёт: события боя без повторов и таблица фаз вместо летописи.

Раньше отчёт рассказывал бой художественной летописью: зачины фаз, флёвор
поддержки и «Ходы 5–7» сливались в длинный текст, где одно и то же («наши ряды
редеют») повторялось по нескольку раз. Теперь бой описан таблицей фаз и списком
событий:

  * таблица несёт числа (дистанция, строй, дух, работа лучников);
  * события — короткие факты по ходам, каждый назван один раз;
  * у стены своё место — «условия боя»: пролом, прочность и осадный обоз.
"""
import sys
import random
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from game.battle import resolve_pvp, format_for_attacker, format_for_defender

LIMIT = 5


def _event_lines(text: str) -> list:
    """Строки списка событий: «Ход N · факт»."""
    out, inside = [], False
    for line in text.splitlines():
        if line.startswith("⚑ События боя:"):
            inside = True
            continue
        if inside:
            if line and not line.startswith(" "):
                break
            if line.strip():
                out.append(line.strip())
    return out


def _phase_spans(text: str) -> list:
    """Диапазоны ходов из таблицы фаз: [(1, 2), (3, 4), (5, 10)]."""
    spans = []
    for line in text.splitlines():
        low = line.strip()
        if not low or " · " not in low or not low[:1] in "🏹⚔🗡":
            continue
        chunk = low.split(" · ")[1]
        if not chunk.startswith("ход"):
            continue
        nums = chunk.replace("ходы", "").replace("ход", "").strip().split("–")
        spans.append((int(nums[0]), int(nums[-1])))
    return spans


def test_events_are_factual_and_unique():
    random.seed(11)
    # Состав с родами, которые порождают события: стрелки, конница, наёмники.
    report = resolve_pvp({"melee": 600, "cavalry": 180, "ranged": 200, "mercenary": 100},
                         {"carrier": 200},
                         {"melee": 500, "cavalry": 160, "ranged": 180, "carrier": 200}, 0)
    text = format_for_attacker(report, "Град", "Враг")
    assert len(report["turns"]) >= 5, len(report["turns"])
    events = _event_lines(text)
    assert events, text
    assert len(events) <= LIMIT, events
    assert len(set(events)) == len(events), "событие не должно повторяться дважды"
    for line in events:
        turn, fact = line.split(" · ", 1)
        assert turn.startswith("Ход ") and turn.split()[1].isdigit(), line
        assert fact.strip(), line
    print("1. события боя — по одному разу, списком и с номером хода: OK")


def test_no_empty_event_block():
    """Бой без событий не оставляет пустого заголовка «⚑ События боя:»."""
    random.seed(4)
    report = resolve_pvp({"melee": 300, "carrier": 200}, {}, {"melee": 300, "carrier": 200}, 0)
    text = format_for_attacker(report, "Град", "Враг")
    assert "⚑ События боя:" not in text, text
    print("1a. без событий нет и заголовка: OK")


def test_phase_table_walks_every_turn():
    """Таблица фаз покрывает весь бой: ни один ход не потерян."""
    random.seed(21)
    report = resolve_pvp({"melee": 400, "cavalry": 150, "ranged": 200, "flying": 60},
                         {"carrier": 100}, {"melee": 380, "cavalry": 120, "ranged": 140,
                                            "caster": 20}, 3)
    for attacker in (True, False):
        text = (format_for_attacker(report, "Град", "Враг") if attacker
                else format_for_defender(report, "Град"))
        spans = _phase_spans(text)
        assert spans, text
        assert spans[0][0] == 1, spans
        assert spans[-1][1] == len(report["turns"]), (spans, len(report["turns"]))
        for (_, prev_end), (next_start, _) in zip(spans, spans[1:]):
            assert next_start == prev_end + 1, spans
    print("2. таблица фаз покрывает каждый ход боя: OK")


def test_phase_table_shows_the_ranks():
    """У строя видно, как он истончался: от чего рать пришла и чем кончила.

    Строка своя у каждой стороны, и в ней же стоит дух: убыток, доля чужих
    стрел и дух одной стороны читаются вместе.
    """
    random.seed(7)
    report = resolve_pvp({"melee": 400, "cavalry": 150, "ranged": 200, "flying": 60},
                         {}, {"melee": 380, "cavalry": 120, "ranged": 140, "caster": 20}, 5)
    text = format_for_attacker(report, "Град", "Враг")
    ranks = [ln for ln in text.splitlines() if ln.strip().startswith("наш строй")]
    assert ranks, text
    start = report["combat_a_total"]
    assert str(start) in ranks[0], (start, ranks[0])
    assert "→" in ranks[0], ranks[0]
    total_end = report["turns"][-1]["attackers"]
    assert str(total_end) in ranks[-1], (total_end, ranks[-1])
    print("3. в таблице фаз видно, как редел строй: OK")


def test_breach_is_told_once_in_conditions():
    """Пролом рассказан один раз — в «условиях боя», а не ещё и в событиях.

    Раньше о нём говорили трижды: в «причине», в «условиях» и событием хода.
    У стены своё место — «условия боя» с прочностью и номером хода.
    """
    random.seed(5)
    report = resolve_pvp({"melee": 900, "cavalry": 300, "ranged": 400, "mercenary": 200},
                         {"carrier": 300, "healer": 60},
                         {"melee": 500, "cavalry": 200, "ranged": 200, "carrier": 200}, 3,
                         siege_train=True, march_kind="siege", atk_power_mult=1.15)
    wall = report.get("wall") or {}
    if not wall.get("breached"):
        print("4. пролома не случилось — проверка пропущена: OK")
        return
    text = format_for_attacker(report, "Град", "Враг")
    events = _event_lines(text)
    assert len(events) <= LIMIT, events
    assert not any("пролом" in event.lower() for event in events), events
    breach = "проломлена на {}-м ходу".format(wall["breach_round"])
    assert text.count(breach) == 1, (breach, text)
    print("4. пролом рассказан один раз — в условиях боя: OK")


def test_no_lyric_blocks_left():
    """Зачина с погодой и финальных художественных строк в отчёте больше нет."""
    random.seed(3)
    report = resolve_pvp({"melee": 300, "ranged": 100}, {}, {"melee": 200}, 0,
                         place=(12, 40))
    for text in (format_for_attacker(report, "Град", "Враг"),
                 format_for_defender(report, "Град")):
        low = text.lower()
        assert "поле перерезано" not in low, text
        assert "земля гудела" not in low, text
        assert "отступление было горьким" not in low, text
        assert "победный клич" not in low, text
        assert "✦" not in text, text
    print("5. лирики в отчёте не осталось: OK")


if __name__ == "__main__":
    test_events_are_factual_and_unique()
    test_no_empty_event_block()
    test_phase_table_walks_every_turn()
    test_phase_table_shows_the_ranks()
    test_breach_is_told_once_in_conditions()
    test_no_lyric_blocks_left()
    print("\nСтрогий отчёт боя — проверки пройдены.")
