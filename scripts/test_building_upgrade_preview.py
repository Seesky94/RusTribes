from pathlib import Path
text = Path('screens/construction.py').read_text(encoding='utf-8')
assert '📈 Улучшение:' in text
assert 'building_parameter_text(b, target, player["nation"])' in text
assert 'Стоимость:' in text and 'Время:' in text
print('Предпросмотр улучшения здания: OK')
