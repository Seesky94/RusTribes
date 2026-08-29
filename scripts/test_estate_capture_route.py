from pathlib import Path
text = Path('main.py').read_text(encoding='utf-8')
assert '⚔ захватить владение' in text
assert 'raw.startswith("захватить владение ")' in text
assert 'int(parts[-2]), int(parts[-1])' in text
assert 'await handle_estate_capture' in text
print('Маршрут захвата владения: OK')
