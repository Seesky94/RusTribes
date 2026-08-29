import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from game.worldmap import travel_seconds


def test_expedition_distance_changes_duration():
    near = travel_seconds(100, 100, 101, 100, base=30, per_dist=60)
    far = travel_seconds(100, 100, 111, 100, base=30, per_dist=60)
    assert far > near


if __name__ == "__main__":
    test_expedition_distance_changes_duration()
    print("expedition travel: OK")
