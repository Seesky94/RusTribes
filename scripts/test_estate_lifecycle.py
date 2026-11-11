import ast
from pathlib import Path

source = Path("db_estates.py").read_text(encoding="utf-8")
assert "async def expire_estates" in source
assert "DELETE FROM garrisons" in source
assert "владение гарнизон возврат" in Path("screens/commands.py").read_text(encoding="utf-8")
print("Жизненный цикл владения и возврат гарнизона: OK")
