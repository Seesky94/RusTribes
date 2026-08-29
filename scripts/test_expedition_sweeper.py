from pathlib import Path

text = Path('main.py').read_text(encoding='utf-8')
assert 'sent_army = done.get("army") or {}' in Path('game/tick.py').read_text(encoding='utf-8')
assert 'return_expedition_army' in Path('game/tick.py').read_text(encoding='utf-8')
assert 'return_expedition_army(vk_id, sent_army' in Path('game/tick.py').read_text(encoding='utf-8')
assert 'expedition_id = r["expedition_rowid"]' in Path('db.py').read_text(encoding='utf-8')
assert 'SELECT rowid AS expedition_rowid' in Path('db.py').read_text(encoding='utf-8')
assert 'for vk_id, tier_n in done' not in text
print('Возврат экспедиции: OK')
