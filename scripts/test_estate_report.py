import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from game.estates import format_capture

report = {"title": "Разбойничье гнездо", "won": False, "power": 60, "guard": 262, "losses": {"melee": 6}}
text = format_capture(report, None)
assert "Сторожа оказалась" not in text
assert "Оборона владения" in text
assert "melee" not in text
assert "−6" in text
print("Отчёт владения: OK")
