import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from main import MENU_ALIASES, TOP_LEVEL_COMMANDS, command_name, norm

cases = {
    "📋 Меню": "меню",
    "🏗 Строительство": "строительство",
    "⚔ Армия": "армия",
    "🗺 Карта": "карта",
    "↩ Назад": "назад",
    "⛏ Курган ур.2 29 111": "⛏ курган ур.2 29 111",
}
for source, expected in cases.items():
    assert norm(source) == expected, (source, norm(source), expected)

for command in TOP_LEVEL_COMMANDS:
    assert command_name(command) == command.split(" ", 1)[0]

assert "Меню" not in MENU_ALIASES
assert command_name("🏞 Владения") == "владения"
assert command_name("владение захват 10 20") == "владение"
print("Классификация команд: OK")
