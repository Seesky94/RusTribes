import asyncio
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import db
from game.kurgans import TIERS, resolve_expedition
from game.units import army_carry


def test_expedition_report_uses_sent_army():
    army = {"melee": 3, "carrier": 2}
    report = resolve_expedition(TIERS[0], army, 1)
    assert report["carry"] == army_carry(army)
    assert all(value >= 0 for value in report["losses"].values())


def test_expedition_schema_has_single_id_column():
    text = Path("db_schema.py").read_text(encoding="utf-8")
    schema = text.split("_CREATE_EXPEDITIONS =", 1)[1].split('"""', 2)[1]
    assert schema.count("id INTEGER PRIMARY KEY") == 1


def test_route_aliases_are_present():
    """Маршрутизация переехала из main.py в screens/: проверяем там."""
    router = Path("screens/router.py").read_text(encoding="utf-8")
    commands = Path("screens/commands.py").read_text(encoding="utf-8")
    assert "⏳ текущие дела" in router
    assert '"🏞 владения"' in commands


def main():
    """Раннер запускает файл целиком — без этого блока проверки молчали."""
    checks = [name for name in sorted(globals()) if name.startswith("test_")]
    for name in checks:
        globals()[name]()
        print("  ✓ {}".format(name))
    print("\nРЕГРЕССИИ ПРОЙДЕНЫ: {} проверок".format(len(checks)))


main()
