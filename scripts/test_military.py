import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from game.military import can_attack, march_type

assert march_type("attack").attack_multiplier == 1.0
assert march_type("raid").loot_share > march_type("attack").loot_share
assert march_type("rally").attack_multiplier == 1.0, "сбор бьёт город наравне с походом"
# Осадный снаряд (обоз и таран Осадной гильдии) — базовая механика «Похода»:
# у грабежа, рабов и налёта его нет, у сбора есть (он возит его своим путём).
assert march_type("attack").siege_train is True
assert march_type("rob").siege_train is False
assert march_type("slaves").siege_train is False
assert march_type("raid").siege_train is False
assert march_type("rally").siege_train is True
assert can_attack("2020-01-01 00:00:00", int(time.time()))
assert not can_attack("2999-01-01 00:00:00", int(time.time()))
print("military tests passed")
