from pathlib import Path
text = Path('main.py').read_text(encoding='utf-8')
assert 'upgrade_txt = ""' in text
assert '📈 Улучшение:' in text
assert 'next_value - current_value' in text
print('Предпросмотр улучшения здания: OK')
