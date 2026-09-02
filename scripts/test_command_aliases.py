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
assert ns['norm']('🏠 домой') == 'домой'
assert ns['norm']('↩ Назад') == 'назад'
assert ns['norm']('🗺 Карта\x1b') == 'карта'
assert 'async def route_message' in Path('screens/router.py').read_text(encoding='utf-8')
assert Path('screens/router.py').read_text(encoding='utf-8').count('async def route_message') == 1
print('Алиасы команд: OK')
