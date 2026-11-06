import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from game.estates import format_capture

report = {"title": "Разбойничье гнездо", "won": False, "power": 60, "guard": 262,
          "losses": {"melee": 6, "cavalry": 9}}
text = format_capture(report, None)
assert "Сторожа" not in text
assert "Дикая ватага отбилась" in text
assert "melee" not in text
assert "−6" in text
# Потери — как в карточке боя: заголовок со значком и по роду на строку,
# рода идут по величине потерь, а не в порядке словаря.
assert "⚔ Потери:" in text and "⚰" not in text, text
assert "  • конница −9" in text and "  • пехота −6" in text, text
assert text.index("конница") < text.index("пехота"), text
print("Отчёт владения: OK")
