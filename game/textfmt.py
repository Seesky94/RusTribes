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

# Родительный падеж ресурсов: «150 дерева», «1400 золота». Им говорят и цена
# на карточке, и донесение о чужом обозе — одной формой, чтобы «дерево»
# и «дерева» не разъезжались по экранам.
RESOURCE_GENITIVE = {
    "gold": "золота", "wood": "дерева", "grain": "еды",
    "stone": "камня", "iron": "железа", "silver": "серебра",
}


def num(value, digits: int = 1) -> str:
    """Число без хвоста «.0»: 120, а не 120.0; 12.5 остаётся 12.5.

    Дробная часть нужна там, где она есть (приход 159.2 золота в час), но
    целое число с «.0» читается как выгрузка из таблицы.
    """
    value = round(float(value), digits)
    if abs(value - round(value)) < 10 ** (-digits):
        return str(int(round(value)))
    return ("{:." + str(digits) + "f}").format(value)


def warriors(count: int) -> str:
    """«1 воин · 2 воина · 5 воинов» — для счёта в тексте."""
    return "{} {}".format(count, plural(count, "воин", "воина", "воинов"))


def cells(count: int) -> str:
    """«1 клетка · 2 клетки · 5 клеток» — расстояние и радиус."""
    return "{} {}".format(count, plural(count, "клетка", "клетки", "клеток"))


def silver(count) -> str:
    """«1 серебро · 2 серебра · 5 серебра» — цена и награда."""
    return "{} {}".format(count, "серебро" if float(count) == 1 else "серебра")


def gold(count) -> str:
    """«1 золото · 2 золота · 5 золота» — цена и добыча."""
    return "{} {}".format(count, "золото" if float(count) == 1 else "золота")


def amount_word(code: str, value, title: str) -> str:
    """Слово ресурса при числе: «1 дерево», но «150 дерева».

    `title` — имя в именительном, его даёт вызывающий: у экранов оно
    с заглавной, у казны братчины — со строчной.
    """
    return title if float(value) == 1 else RESOURCE_GENITIVE.get(code, title)


def plural(count: int, one: str, few: str, many: str) -> str:
    """Русское согласование числительного: 1 житель · 2 жителя · 5 жителей.

    Нужно там, где число стоит перед предметом: «уведено 3 жителя», а не
    «3 жителей». Исключение — 11–14: они всегда идут с формой «жителей».
    """
    tail = abs(int(count)) % 100
    if 11 <= tail <= 14:
        return many
    last = tail % 10
    if last == 1:
        return one
    if last in (2, 3, 4):
        return few
    return many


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
