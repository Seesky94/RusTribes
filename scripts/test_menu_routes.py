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
menu_part = common.split('def kb_menu()', 1)[1].split('def kb_map_nav()', 1)[0]
assert 'Текущие дела' not in menu_part
assert 'Владения' not in menu_part
# «🤝 Братчина» — раздел главной клавиатуры (21.09): в «📋 Меню» её быть не
# должно, иначе игрок ходил бы в одно место двумя путями.
# kb_main умеет добавить строки конкретного экрана (`first_rows`) — «Текущие
# дела» кладёт туда отчёты дня; остальные разделы остаются на месте.
assert 'def kb_main(first_rows=None)' in common
main_part = common.split('def kb_main(', 1)[1].split('def kb_menu()', 1)[0]
assert '🤝 Братчина' in main_part, 'на главной клавиатуре нет братчины'
assert main_part.index('🤝 Братчина') < main_part.index('📋 Меню'), \
    'братчина должна стоять перед «📋 Меню»'
assert '🤝 Братчина' not in menu_part, 'братчина осталась в «📋 Меню»'
assert 'handle_clan(message, player' in main
print('Меню списков и братчины: OK')
