import json
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from game import worldmap

assert worldmap.terrain_at(10, 180) != "🌾"
assert worldmap.biome_square(20) == "⬜"
assert worldmap.biome_square(100) == "🟩"
assert worldmap.biome_square(180) == "🟨"
print("Рендер карты без пшеничных клеток: OK")
