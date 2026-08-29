import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from game.estates import CAPTURE_TIERS, resolve_player_capture

strong = {"melee": 100}
weak = {"melee": 1}
assert resolve_player_capture(CAPTURE_TIERS[0], strong, weak)["won"]
assert not resolve_player_capture(CAPTURE_TIERS[2], weak, strong)["won"]
print("Бой за владение игрока: OK")
