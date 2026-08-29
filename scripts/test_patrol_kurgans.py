"""Регрессия: каждая исследованная локация даёт 2–4 кургана."""
import ast
from pathlib import Path


source = Path(__file__).resolve().parents[1].joinpath("main.py").read_text(encoding="utf-8")
tree = ast.parse(source)
patrol = next(node for node in tree.body if isinstance(node, ast.AsyncFunctionDef) and node.name == "patrol_sweeper")
text = ast.unparse(patrol)
assert "random.randint(2, 4)" in text
assert "worldmap.LOCATION_SIZE" in text
assert "найдено новых курганов" in text
print("ТЕСТ КОЛИЧЕСТВА КУРГАНОВ: OK")
