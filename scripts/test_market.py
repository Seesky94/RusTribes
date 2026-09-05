from pathlib import Path
main = Path('main.py').read_text(encoding='utf-8')
market = Path('screens/market.py').read_text(encoding='utf-8')
schema = Path('db_schema.py').read_text(encoding='utf-8')
queries = Path('db_queries.py').read_text(encoding='utf-8')
assert '🛒 Рынок' in market or '🛒 Рынок' in main
# Экран рынка вынесен в screens/market.py; main.py подключает его импортом.
assert 'async def send_market_menu' in market
assert 'from screens.market import send_market_menu' in main
assert 'рынок выставить' in market and 'рынок купить' in market
assert 'CREATE TABLE IF NOT EXISTS market_orders' in schema
assert 'async def create_market_order' in queries
assert 'async def buy_market_order' in queries
print('Рынок: OK')
