from pathlib import Path

text = Path('main.py').read_text(encoding='utf-8')
assert '"🏆 списки": "списки"' in text
assert '"🤝 братчина": "братчина"' in text
assert 'await top_players()' in text
menu_section = text.split('def kb_menu()', 1)[1].split('def kb_map_nav()', 1)[0]
assert 'Текущие дела' not in menu_section
assert 'Владения' not in menu_section
assert 'handle_clan(message, player' in text
print('Меню списков и братчины: OK')
