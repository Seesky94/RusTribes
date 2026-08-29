from pathlib import Path

text = Path('main.py').read_text(encoding='utf-8')
required = (
    'карта X Y', 'исследовать', 'патруль X Y', 'курган X Y',
    'владение захват X Y', 'владение гарнизон X Y',
    'владение гарнизон возврат', 'отряд X Y пехота 10 обозники 2',
    'строить здание', 'нанять юнит N',
    'продать N ресурс', 'купить N ресурс', 'дань X Y ресурс N',
)
for item in required:
    assert item in text, item
assert 'await message.answer(INFO_TEXT, keyboard=kb_menu())' in text
print('Инфо и команды: OK')
