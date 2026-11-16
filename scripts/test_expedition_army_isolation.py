from pathlib import Path

text = Path("db_expeditions.py").read_text(encoding='utf-8')
assert 'async def return_expedition_army' in text
start = text.index('async def grant_expedition_finds')
end = text.index('\n\n\n', start)
block = text[start:end]
# В момент раскопки начисляются только находки, которые нельзя потерять в
# дороге (оберег и артефакт). Добро едет домой обозом и начисляется по
# возвращении, а армию города этот путь не трогает вовсе — иначе он списал бы
# войско, нанятое уже после отправки отряда.
assert 'add_army' not in block, block
assert 'apply_loot' not in block and 'apply_robbery_loot' not in block, block
print('Изоляция армии экспедиции: OK')
