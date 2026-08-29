from pathlib import Path
text=Path('main.py').read_text(encoding='utf-8')
assert '"📜 свитки": "свитки"' in text
assert 'if command in ("свитки", "📜 свитки"):' in text
assert 'await send_scrolls_menu(message, fresh)' in text
print('Маршрут свитков: OK')
