from pathlib import Path

text = Path('screens/router.py').read_text(encoding='utf-8')
assert 'async def handle_navigation_command' in text
assert 'if player and await handle_navigation_command(message, player, raw):' in text
for command in ('карта', 'меню', 'назад', 'влево', 'вправо', 'вверх', 'вниз'):
    assert f'command == "{command}"' in text or f'command in ("влево", "вправо", "вверх", "вниз")' in text
print('Центральная навигация: OK')
