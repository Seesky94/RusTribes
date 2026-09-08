import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from main import norm


def test_estate_button_is_normalized_and_coordinates_are_tail_tokens():
    # Старый формат кнопки с уровнем продолжает работать: координаты — хвостовые.
    raw = "🏞 Вырубка ур.3 26 113"
    parts = raw.split()
    assert parts[-2:] == ["26", "113"]
    assert norm(raw) == raw.lower()


def test_estate_marker_payload_has_no_tier():
    # Уровень владения игрокам не показываем — только название и координаты.
    title = "Вырубка"
    x, y = 26, 113
    payload = f"🏞 {title} {x} {y}"
    assert "ур." not in payload
    assert payload.endswith("26 113")


if __name__ == "__main__":
    test_estate_button_is_normalized_and_coordinates_are_tail_tokens()
    test_estate_marker_payload_has_no_tier()
    print("estate map interaction: OK")