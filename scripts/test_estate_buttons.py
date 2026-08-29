from pathlib import Path

text = Path('main.py').read_text(encoding='utf-8')
assert 'TYPE_BY_CODE.get(e.get("type"))' in text
assert 'elif raw.startswith("🏞 "):' in text
assert 'async def handle_estate_card' in text
assert 'async def handle_estate_capture' in text
assert 'async def handle_estate_garrison' in text
assert 'await db.add_garrison' in text
print('Кнопки владений: OK')
