from pathlib import Path

text = Path('db_queries.py').read_text(encoding='utf-8')
assert 'async def return_expedition_army' in text
start = text.index('async def apply_expedition_rewards')
end = text.index('async def get_estates', start)
assert 'await add_army(vk_id, slot, -min(lost, army[slot]))' not in text[start:end]
print('Изоляция армии экспедиции: OK')
