import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from game.sciences import SCIENCES
from game import tick
from config import SCIENCE_GORODISHE_BASE

assert SCIENCE_GORODISHE_BASE == 1.0
assert all(s.sec >= 5400 for s in SCIENCES)
assert max(s.sec for s in SCIENCES) >= 16800
assert tick.science_per_hour({'gorodishe': {'level': 1}}, set()) == 1.0
assert tick.science_per_hour({'gorodishe': {'level': 5}}, set()) == 5.0
print('science balance: OK')
