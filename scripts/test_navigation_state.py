from pathlib import Path

text = Path('screens/router.py').read_text(encoding='utf-8')
assert text.count('async def handle_navigation_command') == 1
assert text.count('async def route_message') == 1
assert 'elif False:' not in text
assert 'if player and await handle_navigation_command(message, player, raw):' in text
assert 'parts = menu.split(":")' in text
assert 'command == "домой"' in text  # «🏠 домой» центрирует карту на городе
assert 'elif command == "шпионаж":' in text
print('Состояния и навигация: OK')
