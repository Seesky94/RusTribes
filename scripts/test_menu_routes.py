from pathlib import Path

main = Path('screens/router.py').read_text(encoding='utf-8')
common = Path('screens/common.py').read_text(encoding='utf-8')
commands = Path('screens/commands.py').read_text(encoding='utf-8')

assert '"🏆 списки": "списки"' in commands
assert '"🤝 братчина": "братчина"' in commands
assert 'await send_tops_menu(message, player)' in main
# Базовые клавиатуры вынесены в screens/common.py; kb_menu не содержит
# пунктов главного меню («Текущие дела», «Владения» и т.п.).
assert 'def kb_menu()' in common
assert 'def kb_map_nav()' in common
assert 'Текущие дела' not in common.split('def kb_menu()', 1)[1].split('def kb_map_nav()', 1)[0]
assert 'Владения' not in common.split('def kb_menu()', 1)[1].split('def kb_map_nav()', 1)[0]
assert 'handle_clan(message, player' in main
print('Меню списков и братчины: OK')
