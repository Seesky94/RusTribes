# -*- coding: utf-8 -*-
"""Клавиатуры укладываются в лимиты VK: 10 строк, 5 кнопок в строке, 40 всего.

Сверх лимита VK отклоняет клавиатуру целиком: игрок не видит ни экрана, ни
кнопок. Сторож собирает самые плотные клавиатуры игры — общие, братчину,
крепость, списки цифрами и карту в забитом кадре — и сверяет их с лимитом.
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

MAX_ROWS = 10
MAX_IN_ROW = 5
MAX_TOTAL = 40


def _json_of(kb):
    return kb.get_json() if hasattr(kb, "get_json") else kb


def rows_of(kb):
    data = _json_of(kb)
    data = json.loads(data) if isinstance(data, str) else data
    return [row for row in data.get("buttons", []) if row]


def check(name, kb):
    rows = rows_of(kb)
    assert len(rows) <= MAX_ROWS, (name, "строк:", len(rows))
    assert all(len(r) <= MAX_IN_ROW for r in rows), (name, [len(r) for r in rows])
    total = sum(len(r) for r in rows)
    assert total <= MAX_TOTAL, (name, "кнопок:", total)
    return rows


def labels_of(rows):
    return [btn.get("action", {}).get("label", "") for row in rows for btn in row]


def main():
    from screens.clan import kb_clan_main, kb_clan_manage
    from screens.common import (
        kb_army_hub, kb_dismiss, kb_garrisons, kb_hire, kb_hire_menu, kb_info,
        kb_main, kb_map_nav, kb_menu, kb_numbers, kb_settings, kb_tops,
    )
    from screens.keep import kb_keep

    leader = {"member_role": "leader", "member_post": "", "post_voivode": None,
              "post_treasurer": None, "post_scout": None, "post_envoy": None}
    boards = {
        "главная": kb_main(), "меню": kb_menu(), "списки": kb_tops(),
        "инфо": kb_info(), "карта-навигация": kb_map_nav(),
        "настройки": kb_settings(), "армия": kb_army_hub(),
        "найм": kb_hire_menu(), "гарнизоны": kb_garrisons([]),
        "роспуск": kb_dismiss(), "найм 1/5/10": kb_hire(),
        "братчина": kb_clan_main("leader", keep={"level": 3}),
        "управление братчиной": kb_clan_manage(leader),
        "крепость": kb_keep(),
    }
    for name, kb in boards.items():
        rows = check(name, kb)
        labels = labels_of(rows)
        if name == "главная":
            # Сам главный экран — и есть дом: "Главная" и "Назад" на нём
            # были бы кнопками в никуда.
            assert "🏠 Главная" not in labels and "Назад" not in labels, labels
            continue
        assert "🏠 Главная" in labels and "Назад" in labels, (name, labels)
    print("1. 14 клавиатур в лимите 10×5×40, навигация на месте: OK")

    # Списки цифрами: настоящие размеры наук, указов и свитков.
    from game.decrees import DECREES
    from game.sciences import SCIENCES
    from game.scrolls import SCROLLS

    for name, count in (("науки", len(SCIENCES)), ("указы", len(DECREES)),
                        ("свитки", len(SCROLLS))):
        check("цифры: " + name, kb_numbers(count))
        assert "🏠 Главная" in labels_of(rows_of(kb_numbers(count)))
    print("2. списки цифрами (науки, указы, свитки) в лимите: OK")

    # Карта: забитый кадр и пустой. Подписи объектов не влезают целиком —
    # лишние уходят, а навигация и сама карта остаются.
    from screens.map import kb_map_keyboard

    foreign = [{"map_x": 10 + i % 10, "map_y": 10 + i // 10,
                "city_name": "Град{}".format(i)} for i in range(30)]
    estates = [{"x": 20 + i % 10, "y": 20 + i // 10, "type": "pastbische"}
               for i in range(30)]
    camps = [{"x": 40 + i, "y": 40} for i in range(10)]
    keeps = [{"x": 50 + i, "y": 50, "name": "Крепость{}".format(i)}
             for i in range(10)]
    sites = [{"kind": "village", "x": 60 + i, "y": 60} for i in range(3)]

    dense = check("карта плотная", kb_map_keyboard(
        foreign, [], estates, camps, show_archkurgan=True, keeps=keeps,
        sites=sites))
    labels = labels_of(dense)
    assert "🏠 Главная" in labels and "Назад" in labels, labels[-6:]
    assert "💀 Архикурган" in labels, labels

    empty = check("карта пустая", kb_map_keyboard([], [], []))
    empty_labels = labels_of(empty)
    assert "🏠 Главная" in empty_labels and "Назад" in empty_labels
    print("3. карта в забитом кадре и пустая — в лимите: OK")

    # Один объект в кадре обязан остаться кнопкой, а не пропасть.
    one = labels_of(rows_of(kb_map_keyboard(
        [{"map_x": 31, "map_y": 32, "city_name": "Тмутаракань"}], [], [])))
    assert any("Тмутаракань" in label for label in one), one
    print("4. объект в кадре не пропадает из кнопок: OK")

    print("\nЛИМИТЫ КЛАВИАТУР: OK")


if __name__ == "__main__":
    main()
