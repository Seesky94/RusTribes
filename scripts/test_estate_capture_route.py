from pathlib import Path
text = Path('screens/router.py').read_text(encoding='utf-8')
assert '⚔ захватить владение' in text
assert 'await handle_estate_capture' in text
assert 'int(parts[-2]), int(parts[-1])' in text
# Кнопки отправляют текст с заглавной буквы — маршрут идёт по нормализованной команде.
assert 'command.startswith("⚔ захватить владение ") or command.startswith("⚔ атаковать владение ")' in text
# «⚔ Атаковать X Y» с карточки города идёт в планировщик, но не перехватывает владения.
assert 'command.startswith(("⚔ атака ", "⚔ атаковать город ", "⚔ атаковать "))' in text
assert 'not command.startswith("⚔ атаковать владение ")' in text
print('Маршрут захвата владения: OK')
