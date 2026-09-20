# -*- coding: utf-8 -*-
"""Справка «инфо»: игровые команды и как пишутся рода войск.

Проверяем, что:
  * в INFO_TEXT перечислены все ключевые игровые команды;
  * команды найма/роспуска описаны в актуальном виде (род + число);
  * есть отдельный раздел про то, как писать рода в командах;
  * каждая короткая форма рода из справки реально понимается resolve_unit;
  * в INFO_TEXT нет HTML-тегов (в чате ВК они не рендерятся).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from game.units import UNITS, command_names, resolve_unit
from screens.commands import INFO_TEXT

text = Path('screens/commands.py').read_text(encoding='utf-8')

required = (
    'карта X Y', 'исследовать', 'патруль X Y', 'шпионаж X Y',
    'курганы', 'разорить лагерь X Y',
    'строить <здание>', 'улучшить <здание>',
    'нанять <род> <число>', 'распустить <род> <число>', 'распустить все <род>',
    'атака X Y', 'грабёж X Y', 'рабы X Y',
    'налёт X Y', 'отряд X Y пехота 10 обозники 2',
    'подмога X Y', 'сбор X Y',
    'владения', 'владение X Y', 'владение захват X Y',
    'владение гарнизон X Y', 'владение гарнизон возврат',
    'продлить владение X Y', 'достроить <здание>',
    'братчина переименовать <название>',
    'рынок выставить дерево 100 3', 'рынок купить 1 10', 'рынок снять 1',
    'продать 100 дерево', 'дань X Y дерево 100',
    'исследования', 'свитки', 'братчина', 'текущие дела',
    'вести', 'списки', 'настройки', 'достижения',
)
for item in required:
    assert item in text, item

assert 'await message.answer(INFO_TEXT, keyboard=kb_menu())' in Path(
    'screens/router.py').read_text(encoding='utf-8')

# Раздел про рода войск: канон каждого рода назван, короткие формы понимаются.
assert 'Как писать рода войск' in INFO_TEXT, 'нет раздела про рода войск'
for u in UNITS:
    names = command_names(u.code)
    assert names[0] in INFO_TEXT, 'канон рода не назван: {}'.format(names[0])
    for name in names:
        got = resolve_unit(name)
        assert got is not None and got.code == u.code, (name, u.code)

# HTML-теги в ВК-чате не рендерятся — их быть не должно.
assert '<b>' not in INFO_TEXT and '</b>' not in INFO_TEXT, 'HTML-теги в INFO_TEXT недопустимы'

print('Инфо и команды: OK')
