import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from game.worldmap import movement_seconds, travel_seconds


def test_each_cell_adds_time():
    near = movement_seconds(10, 10, 11, 10, seconds_per_cell=60)
    far = movement_seconds(10, 10, 16, 10, seconds_per_cell=60)
    assert near > 0
    assert far > near


def test_travel_time_is_not_constant():
    near = travel_seconds(10, 10, 11, 10, base=60, per_dist=90)
    far = travel_seconds(10, 10, 21, 10, base=60, per_dist=90)
    assert far > near


if __name__ == "__main__":
    test_each_cell_adds_time()
    test_travel_time_is_not_constant()
    print("movement navigation: OK")
