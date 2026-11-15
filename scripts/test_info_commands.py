# -*- coding: utf-8 -*-
"""Справка «инфо»: шапка, разделы и как пишутся рода войск.

Справка живёт не одной карточкой, а короткой шапкой и разделом на каждое дело
(«инфо карта», «инфо война», …): в одну карточку она не влезала на телефон —
4,9 тысячи знаков уезжали игроку двумя сообщениями, и кнопки были во втором.

Проверяем, что:
  * в шапке и разделах перечислены все ключевые игровые команды;
  * команды найма/роспуска описаны в актуальном виде (род + число);
  * есть раздел про то, как писать рода, и короткие формы рода реально
    понимаются resolve_unit;
  * у кнопки каждого раздела есть свой ключ, а подпись кнопки не совпадает
    с игровой кнопкой на экранах (алиасы — один словарь: раздел «🏞 Владения»
    перекрыл бы главную кнопку «🏞 Владения»);
  * каждая часть справки укладывается в одно сообщение ВК, а строки — в экран
    телефона;
  * в справке нет HTML-тегов (в чате ВК они не рендерятся).
"""
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from game.units import UNITS, command_names, resolve_unit
from screens.commands import INFO_HEAD, INFO_SECTIONS, MENU_ALIASES, _btn_key

PARTS = (("шапка", INFO_HEAD),) + tuple(
    (key, text) for key, _label, text in INFO_SECTIONS)
INFO_ALL = "".join(text for _name, text in PARTS)
SECTION_LABELS = {_btn_key(label) for _key, label, _text in INFO_SECTIONS}

required = (
    'карта X Y', 'исследовать', 'патруль X Y', 'шпионаж X Y',
    'курганы', 'разорить лагерь X Y',
    'строить <здание>', 'улучшить <здание>',
    'нанять <род> <число>', 'распустить <род> <число>', 'распустить все <род>',
    'атака X Y', 'грабёж X Y', 'рабы X Y',
    'налёт X Y', 'отряд X Y пехота 10 обозники 2',
    'подмога X Y', 'сбор X Y',
    # Новые ходы (13.11): рать без витязей, половина гарнизона, половина
    # навстречу врагу и десяток, что остаётся у стен при сборе.
    'поход без витязей X Y', 'вернуть половину X Y',
    'встретить отрядом N', 'сбор в бой оставив десяток',
    'владения', 'владение X Y', 'владение захват X Y',
    'владение гарнизон X Y', 'владение гарнизон возврат',
    'продлить владение X Y', 'достроить <здание>',
    # В списке нет редкостей с кнопками (переименование братчины за серебро,
    # ник и перенос города, «дальше»): справку чистили 22.09 — она занимала
    # ~4 980 знаков и уезжала игроку двумя сообщениями вместо одной карточки.
    'рынок выставить дерево 100 3', 'рынок купить 1 10', 'рынок снять 1',
    'продать 100 дерево', 'дань X Y дерево 100',
    'исследования', 'свитки', 'братчина', 'текущие дела',
    'вести', 'списки', 'настройки', 'достижения', 'журнал',
)
for item in required:
    assert item in INFO_ALL, item

# Разделы — свой ключ у каждого: пропадёт ключ, раздел станет недостижим.
assert len(SECTION_LABELS) == len(INFO_SECTIONS), "подписи разделов повторяются"
for key, label, text in INFO_SECTIONS:
    assert text.startswith(label.split(" ", 1)[-1]) or text, (key, label)
    assert MENU_ALIASES.get(_btn_key(label)) == "инфо {}".format(key), label
assert MENU_ALIASES.get(_btn_key("◀ Все разделы")) == "инфо"

# Роутер: «инфо» отдаёт шапку, «инфо <ключ>» — раздел, и клавиатура у обоих общая.
router = Path('screens/router.py').read_text(encoding='utf-8')
assert 'await message.answer(info_section(key) or INFO_HEAD, keyboard=kb_info())' in router
assert 'INFO_HEAD, info_section,' in router, 'роутер берёт справку по частям'

# Раздел про рода войск: канон каждого рода назван, короткие формы понимаются.
units = [text for key, _label, text in INFO_SECTIONS if key == "рода"]
assert units, 'нет раздела про рода войск'
units = units[0]
for u in UNITS:
    names = command_names(u.code)
    assert names[0] in units, 'канон рода не назван: {}'.format(names[0])
    for name in names:
        got = resolve_unit(name)
        assert got is not None and got.code == u.code, (name, u.code)

# Подписи кнопок разделов не совпадают с игровыми кнопками: алиасы — один
# словарь, и поздняя запись молча перекрывает раннюю.
for path in sorted(Path('screens').glob('*.py')):
    for label in re.findall(r'Text\("([^"]+)"\)', path.read_text(encoding='utf-8')):
        assert _btn_key(label) not in SECTION_LABELS, (path.name, label)

# HTML-теги в ВК-чате не рендерятся — их быть не должно.
assert '<b>' not in INFO_ALL and '</b>' not in INFO_ALL, 'HTML-теги в справке недопустимы'

# ВК не принимает сообщение длиннее 4096 знаков, а каждая часть едет одна.
for name, text in PARTS:
    assert len(text) <= 4096, 'раздел «{}» не влезает в письмо: {} знаков'.format(
        name, len(text))
    for line in text.split("\n"):
        assert len(line) <= 64, '«{}»: строка перенесётся на телефоне: «{}»'.format(
            name, line)

print('Инфо и команды: OK ({} частей, {} знаков, самый большой раздел {} знаков)'.format(
    len(PARTS), len(INFO_ALL), max(len(text) for _name, text in PARTS)))
