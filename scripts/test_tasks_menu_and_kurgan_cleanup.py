from pathlib import Path

text = Path("screens/expeditions.py").read_text(encoding="utf-8")
db_text = Path("db_queries.py").read_text(encoding="utf-8")
tasks_text = Path("screens/tasks.py").read_text(encoding="utf-8")

# 1. Курган удаляется из разведанных после успешного старта экспедиции.
assert "await db.delete_discovery(discovery_id)" in text
assert "if discovery_id:" in text
# Удаление происходит после старта экспедиции и списания войска.
start = text.index("async def try_expedition")
end = text.index("async def march_science_mult", start)
block = text[start:end]
assert block.index("await db.start_expedition") < block.index("await db.delete_discovery(discovery_id)")

# 2. «Текущие дела»: стройки из уровней, а не из исследований (screens/tasks.py).
assert 'data.get("target_level") and data.get("ready_at")' in tasks_text
assert "🔨 {} → ур. {} — {}" in tasks_text
assert 'db.get_research(player["vk_id"])' in tasks_text

# 3. Экспедиции на курганы показываются все, с названием тира.
assert 'await db.get_expeditions(player["vk_id"])' in tasks_text
assert "⛏ Экспедиция: {} ({},{}) — {}" in tasks_text

# 4. Поход, разведка, патруль, шпионаж и караваны отображаются.
assert "⚔ Поход: {} на ({},{}) — {}" in tasks_text
assert "👁 Разведка ({},{}) — {}" in tasks_text
assert "🛡 Патруль ({},{}) — {}" in tasks_text
assert "🕵 Шпионаж ({},{}) — {}" in tasks_text
assert "🐎 Караван: {} → ({},{}) — {}" in tasks_text

# 5. В db есть чтение активных караванов.
assert "async def get_transfers(vk_from: int)" in db_text

print("КУРГАН-КЛИНИНГ И ТЕКУЩИЕ ДЕЛА: OK")
