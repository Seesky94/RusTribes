from pathlib import Path
text = Path('main.py').read_text(encoding='utf-8')
assert 'async def handle_estate_capture' in text
assert 'await handle_estate_capture(message, fresh' in text
assert 'Владение захвачено' in text
print('Действия владений: OK')
