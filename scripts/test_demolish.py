from pathlib import Path

source = Path("db_queries.py").read_text(encoding="utf-8")
assert "async def demolish_building" in source
assert "int(amount * 0.8)" in source
assert "🧱 Снести здание" in Path("screens/construction.py").read_text(encoding="utf-8")
print("Снос здания и возврат 80%: OK")
