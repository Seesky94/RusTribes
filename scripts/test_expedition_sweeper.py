from pathlib import Path

tick = Path('game/tick.py').read_text(encoding='utf-8')
main = Path('main.py').read_text(encoding='utf-8')

# Войско было списано при отправке, поэтому выжившие возвращаются именно из
# отправленного состава — общим помощником (game/outcome), а не взамен армии.
# Домой они идут обратным маршем с добычей в обозе: ни телепорта, ни склада
# на месте нет (добро начисляет дорога, см. game/sweepers._process_march).
assert 'sent_army = done.get("army") or {}' in tick
assert 'field=sent_army)' in tick
assert 'field=sent_army, home=vk_id)' not in tick, \
    'выжившие не должны падать в городскую рать'
assert '_schedule_returns([(vk_id, sent_army)]' in tick
assert 'loot_by_owner={vk_id: loot}' in tick
assert 'grant_expedition_finds(vk_id, exp_report)' in tick
# Сбой разбора возвращает рать целиком, без потерь и добычи.
assert 'return_expedition_army(vk_id, done.get("army") or {}' in tick

db_text = Path("db_expeditions.py").read_text(encoding='utf-8')
# Возврат по rowid (не по vk_id) и атомарный выбор DELETE…RETURNING —
# миграция заберёт ровно одну миссию, даже если тик и фоновый задачник гонятся.
assert 'DELETE FROM expeditions WHERE rowid IN' in db_text
assert 'RETURNING rowid AS expedition_rowid' in db_text
assert 'for vk_id, tier_n in done' not in main
del db_text
print('Возврат экспедиции: OK')
