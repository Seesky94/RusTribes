from pathlib import Path

text = Path('screens/expeditions.py').read_text(encoding='utf-8')
start = text.index('async def try_expedition')
end = text.index('async def march_science_mult', start)
block = text[start:end]
# Войско уходит заявкой (take_army) и раньше, чем занимается курган: иначе два
# нажатия подряд вывели бы одну рать дважды, а насыпь досталась бы обоим.
assert block.index('await db.take_army(player["vk_id"], sent)') < block.index(
    'await db.start_expedition(player["vk_id"], tier_cfg.tier')
# Курган занят чужой ратью — войско возвращается домой, а не пропадает.
assert 'await db.add_army_multi(player["vk_id"], sent)' in block
assert 'expedition start failed' in block
assert 'return_expedition_army' in Path('game/tick.py').read_text(encoding='utf-8')
print('Запуск экспедиции: OK')
