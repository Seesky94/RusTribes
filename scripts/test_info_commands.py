from pathlib import Path

text = Path('screens/commands.py').read_text(encoding='utf-8')
required = (
    'карта X Y', 'исследовать', 'патруль X Y', 'шпионаж X Y',
    'курганы', 'разорить лагерь X Y',
    'строить <здание>', 'улучшить <здание>', 'нанять <род войска> N',
    'атака X Y', 'грабёж X Y', 'рабы X Y',
    'налёт X Y', 'осада X Y', 'отряд X Y пехота 10 обозники 2',
    'подмога X Y', 'сбор X Y',
    'владения', 'владение X Y', 'владение захват X Y',
    'владение гарнизон X Y', 'владение гарнизон возврат',
    'рынок выставить дерево 100 3', 'рынок купить 1 10', 'рынок снять 1',
    'продать 100 дерево', 'дань X Y дерево 100',
    'исследования', 'свитки', 'братчина', 'текущие дела',
    'вести', 'списки', 'настройки', 'достижения',
)
for item in required:
    assert item in text, item
assert 'await message.answer(INFO_TEXT, keyboard=kb_menu())' in Path('screens/router.py').read_text(encoding='utf-8')
# HTML-теги в ВК-чате не рендерятся — их быть не должно.
assert '<b>' not in text.split('INFO_TEXT = (')[1].split(')')[0], 'HTML-теги в INFO_TEXT недопустимы'
print('Инфо и команды: OK')
