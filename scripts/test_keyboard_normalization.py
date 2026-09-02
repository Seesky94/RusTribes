from pathlib import Path
import ast

text = Path('screens/commands.py').read_text(encoding='utf-8')
module = ast.parse(text)
ns = {'re': __import__('re')}
for node in module.body:
    if isinstance(node, ast.Assign) and any(getattr(t, 'id', None) == 'MENU_ALIASES' for t in node.targets):
        exec(compile(ast.Module([node], []), '<test>', 'exec'), ns)
    if isinstance(node, ast.FunctionDef) and node.name in ('_btn_key', 'norm'):
        exec(compile(ast.Module([node], []), '<test>', 'exec'), ns)
norm = ns['norm']
for source, expected in {
    '📋 Меню': 'меню', '🏗 Строительство': 'строительство',
    '🏞 Владения': 'владения', '⚔ Армия': 'армия', '🗺 Карта': 'карта',
    '📜 Исследования': 'исследования', '🏆 Списки': 'списки',
    '🤝 Братчина': 'братчина', '⬅ влево': 'влево', '⬇ вниз': 'вниз',
    '🏠 домой': 'домой', 'Назад': 'назад', '↩ Назад': 'назад',
}.items():
    assert norm(source) == expected, (source, norm(source), expected)
main = Path('screens/router.py').read_text(encoding='utf-8')
assert 'parts = menu.split(":")' in main
assert 'len(parts) == 3' in main
print('Нормализация клавиатуры: OK')
