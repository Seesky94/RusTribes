from pathlib import Path

text = Path('main.py').read_text(encoding='utf-8')
assert 'sent_army = done.get("army") or {}' in Path('game/tick.py').read_text(encoding='utf-8')
assert 'return_expedition_army' in Path('game/tick.py').read_text(encoding='utf-8')
assert 'return_expedition_army(vk_id, sent_army' in Path('game/tick.py').read_text(encoding='utf-8')
db_text = Path('db_queries.py').read_text(encoding='utf-8')
# Возврат по rowid (не по vk_id) и атомарный выбор DELETE…RETURNING —
# миграция заберёт ровно одну миссию, даже если тик и фоновый задачник гонятся.
assert 'DELETE FROM expeditions WHERE rowid IN' in db_text
assert 'RETURNING rowid AS expedition_rowid' in db_text
assert 'for vk_id, tier_n in done' not in text
del db_text
print('Возврат экспедиции: OK')
