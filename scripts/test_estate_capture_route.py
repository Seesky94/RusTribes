from pathlib import Path
text = Path('main.py').read_text(encoding='utf-8')
assert '⚔ захватить владение' in text
assert 'await handle_estate_capture' in text
assert 'int(parts[-2]), int(parts[-1])' in text
# Кнопки отправляют текст с заглавной буквы — маршрут идёт по нормализованной команде.
assert 'command.startswith("⚔ захватить владение ") or command.startswith("⚔ атаковать владение ")' in text
assert 'command.startswith("⚔ атаковать город ")' in text
print('Маршрут захвата владения: OK')
