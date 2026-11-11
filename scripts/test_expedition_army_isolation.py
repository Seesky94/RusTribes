from pathlib import Path

text = Path("db_expeditions.py").read_text(encoding='utf-8')
assert 'async def return_expedition_army' in text
start = text.index('async def apply_expedition_rewards')
# apply_expedition_rewards — последняя функция в db_expeditions.py
end = len(text)
assert 'await add_army(vk_id, slot, -min(lost, army[slot]))' not in text[start:end]
print('Изоляция армии экспедиции: OK')
