import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from game.buildings import storage_cap

assert storage_cap(0) == 5000
assert storage_cap(1) == 13500
assert storage_cap(5) == 47500
assert storage_cap(10) == 90000
assert storage_cap(12) == 90000
print('storage capacity: OK')
