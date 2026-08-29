"""Кадр карты должен совпадать с локацией 10×10.

Владения одной локации не должны показываться на соседних кадрах,
а стрелки навигации должны листать ровно по одной локации.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from game.worldmap import frame_bounds, render_viewport, SIZE


def test_any_center_inside_location_gives_same_frame():
    # Город игрока (29;111) и любая точка локации дают один и тот же кадр.
    for cx in range(20, 30):
        for cy in range(110, 120):
            assert frame_bounds(cx, cy) == (20, 110, 29, 119), (cx, cy)


def test_estate_of_my_location_never_in_neighbor_frames():
    # Владение (23;115) лежит в локации 20–29 × 110–119.
    x, y = 23, 115
    own = frame_bounds(29, 111)
    assert own[0] <= x <= own[2] and own[1] <= y <= own[3]

    # Соседние кадры (слева/справа/сверху/снизу) не содержат эту клетку.
    for ncx, ncy in ((10, 111), (30, 111), (29, 101), (29, 121)):
        x0, y0, x1, y1 = frame_bounds(ncx, ncy)
        inside = x0 <= x <= x1 and y0 <= y <= y1
        assert not inside, f"клетка ({x};{y}) попала в соседний кадр {x0}-{x1};{y0}-{y1}"


def test_navigation_steps_are_exactly_one_location():
    # Стрелка = сдвиг на 10: из кадра локации всегда попадаешь в соседний.
    left = frame_bounds(20 - 10, 111)
    right = frame_bounds(29 + 1, 111)
    up = frame_bounds(29, 110 - 10)
    down = frame_bounds(29, 119 + 1)
    assert left == (10, 110, 19, 119)
    assert right == (30, 110, 39, 119)
    assert up == (20, 100, 29, 109)
    assert down == (20, 120, 29, 129)


def test_frames_tile_the_whole_map_without_gaps():
    seen = set()
    x = y = 0
    while y < SIZE:
        x0, y0, x1, y1 = frame_bounds(x, y)
        for yy in range(y0, y1 + 1):
            for xx in range(x0, x1 + 1):
                seen.add((xx, yy))
        x = x1 + 1
        if x >= SIZE:
            x = 0
            y = y1 + 1
    assert len(seen) == SIZE * SIZE


def test_render_viewport_draws_exactly_frame_and_no_foreign_estates():
    # В кадре локации 20–29 × 110–119 рисуются только её объекты.
    text = render_viewport(
        25, 115, {},
        kurgans={(23, 115): True},
        estates={(26, 113): True, (15, 115): True},  # вторая — из чужой локации
    )
    rows = [line for line in text.split("\n") if line.startswith("│")]
    assert len(rows) == 10
    assert "⛏" in text          # курган своей локации нарисован
    assert text.count("🏞") == 1  # чужое владение не нарисовано


def test_edge_coordinates_are_clamped():
    assert frame_bounds(-5, -5) == (0, 0, 9, 9)
    assert frame_bounds(999, 999) == ((SIZE - 1) // 10 * 10,) * 2 + (SIZE - 1, SIZE - 1)
    x0, y0, x1, y1 = frame_bounds(999, 999)
    assert (x0, y0, x1, y1) == (190, 190, 199, 199)


if __name__ == "__main__":
    test_any_center_inside_location_gives_same_frame()
    test_estate_of_my_location_never_in_neighbor_frames()
    test_navigation_steps_are_exactly_one_location()
    test_frames_tile_the_whole_map_without_gaps()
    test_render_viewport_draws_exactly_frame_and_no_foreign_estates()
    test_edge_coordinates_are_clamped()
    print("map frame alignment: OK")
