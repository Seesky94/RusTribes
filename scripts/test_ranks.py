import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from game.ranks import TITLES, title_for

assert [name for name, _ in TITLES] == ["Дружинник", "Воевода", "Княжич", "Князь", "Великий князь"]
assert title_for(0) == "Дружинник"
assert title_for(1500) == "Воевода"
assert title_for(18000) == "Великий князь"
print("Звания: OK")
