# -*- coding: utf-8 -*-
"""Мелкое форматирование игровых текстов: перечисления собираются столбиком.

Усилений в игре много и они длинные: стена на десятом уровне, двор волхвов,
набор наук, знамёна, витязи. Одной строкой такое уезжает далеко вправо — в
мессенджере строка переносится сама, и читать «оборона +30% · прочность 3640 ·
залп со стены +15% · входящий залп −10% · штурмующие гибнут на лестницах ·
обход крыльев подавлен · осадный обоз слабеет под залпом» почти невозможно.
Поэтому перечисления бонусов идут по пункту на строку.

Живёт в `game`, а не в `screens`: тексты собирают и игровые модули
(`game/wall.py`, `game/buildings.py`), а не только экраны.
"""

# Потолок одного сообщения ВК — 4096 знаков; длиннее не уходит вовсе (ошибка
# API), и игрок не видит НИЧЕГО вместо части. Держим запас на служебные хвосты.
MAX_MESSAGE_LEN = 4000

BULLET = "• "


def bullets(items, indent: str = "  ") -> str:
    """Пункты столбиком: «  • атака +3%» — по строке на пункт."""
    return "\n".join("{}{}{}".format(indent, BULLET, item) for item in items if item)


def headed(head: str, items, indent: str = "  ") -> str:
    """Заголовок, а под ним столбик пунктов. Пустой список — только заголовок."""
    body = bullets(items, indent)
    return "{}\n{}".format(head, body) if body else head


def split_message(text: str, limit: int = MAX_MESSAGE_LEN) -> list:
    """Разбить длинный текст на части, которые ВК согласен принять.

    Режем по строкам: список владений, вестей или походов рвётся между
    пунктами, а не посреди строки. Строка, которая сама не влезает в сообщение
    (такое бывает у дурацких ников и у чужих имён в логе), режется жёстко.
    Пустые строки не выбрасываются: склеив части через перевод строки, игрок
    читает тот же текст, что был написан (кроме жёстко разрезанных строк).
    """
    if not text:
        return [""]
    if len(text) <= limit:
        return [text]
    parts = []
    cur: list = []
    size = 0
    for line in text.split("\n"):
        while len(line) > limit:
            if cur:
                parts.append("\n".join(cur))
                cur, size = [], 0
            parts.append(line[:limit])
            line = line[limit:]
        add = len(line) + (1 if cur else 0)
        if size + add > limit:
            parts.append("\n".join(cur))
            cur, size = [], 0
            add = len(line)
        cur.append(line)
        size += add
    if cur:
        parts.append("\n".join(cur))
    return parts or [text]
