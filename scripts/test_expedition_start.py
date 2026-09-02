from pathlib import Path
text = Path('screens/expeditions.py').read_text(encoding='utf-8')
start = text.index('async def try_expedition')
end = text.index('async def march_science_mult', start)
block = text[start:end]
assert block.index('await db.start_expedition') < block.index('await db.add_army(player["vk_id"], slot, -count)')
assert 'expedition start failed' in block
assert 'return_expedition_army' in Path('game/tick.py').read_text(encoding='utf-8')
print('Запуск экспедиции: OK')
