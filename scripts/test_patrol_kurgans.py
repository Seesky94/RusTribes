"""Регрессия: количество курганов за патруль ограничено — доля локаций
10×10 с потолком, а не 2–4 с каждой локации (на 30×30 было 126 штук)."""
import ast
from pathlib import Path


source = Path(__file__).resolve().parents[1].joinpath("game/sweepers.py").read_text(encoding="utf-8")
tree = ast.parse(source)
patrol = next(node for node in tree.body if isinstance(node, ast.AsyncFunctionDef) and node.name == "patrol_sweeper")
text = ast.unparse(patrol)
assert "await _patrol_kurgans(vk_id, locations, x, y)" in text
assert "worldmap.LOCATION_SIZE" in text
# Сама весть о разведке собирается отдельным помощником (в неё же идёт строка
# о полных амбарах), поэтому текст ищем в нём.
report = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "_patrol_report")
assert "найдено новых курганов" in ast.unparse(report)
assert "_patrol_report(found, finds, left)" in text
gen = next(node for node in tree.body if isinstance(node, ast.AsyncFunctionDef) and node.name == "_patrol_kurgans")
gen_text = ast.unparse(gen)
assert "random.uniform(config.KURGAN_PATROL_MIN_RATE" in gen_text
assert "min(config.KURGAN_PATROL_MAX" in gen_text
assert "random.randint(2, 4)" not in gen_text
print("ТЕСТ КОЛИЧЕСТВА КУРГАНОВ: OK")
