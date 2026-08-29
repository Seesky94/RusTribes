from pathlib import Path
text = Path('main.py').read_text(encoding='utf-8')
assert 'async def handle_estate_capture' in text
assert 'await handle_estate_capture(message, player' in text
assert 'Владение захвачено' in text
assert 'async def show_estate_capture_planner' in text
assert 'владение захват X Y пехота 10 обозники 2' in text
print('Действия владений: OK')
