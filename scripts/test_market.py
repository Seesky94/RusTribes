from pathlib import Path
text=Path('main.py').read_text(encoding='utf-8'); db=Path('db.py').read_text(encoding='utf-8')
assert '🛒 Рынок' in text
assert 'async def send_market_menu' in text
assert 'рынок выставить' in text and 'рынок купить' in text
assert 'CREATE TABLE IF NOT EXISTS market_orders' in db
assert 'async def create_market_order' in db
assert 'async def buy_market_order' in db
print('Рынок: OK')
