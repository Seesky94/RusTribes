from pathlib import Path
main = Path('screens/router.py').read_text(encoding='utf-8')
text = Path('screens/estates.py').read_text(encoding='utf-8')
assert 'async def handle_estate_capture' in text
assert 'await handle_estate_capture(message, player' in main
assert 'Отряд выступил на захват владения' in text
assert 'async def show_estate_capture_planner' in text
assert 'владение захват X Y пехота 10 обозники 2' in Path('screens/commands.py').read_text(encoding='utf-8')
print('Действия владений: OK')
