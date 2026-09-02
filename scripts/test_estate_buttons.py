from pathlib import Path

text = Path('screens/estates.py').read_text(encoding='utf-8')
main = Path('screens/router.py').read_text(encoding='utf-8')
resolve_text = Path('game/resolve.py').read_text(encoding='utf-8')
sweep_text = Path('game/sweepers.py').read_text(encoding='utf-8')
assert 'TYPE_BY_CODE.get(e.get("type"))' in text
assert 'elif raw.startswith("🏞 "):' in main
assert 'async def handle_estate_card' in text
assert 'async def handle_estate_capture' in text
assert 'async def handle_estate_garrison' in text
assert 'await db.add_garrison' in resolve_text or 'await db.add_garrison' in sweep_text
print('Кнопки владений: OK')
