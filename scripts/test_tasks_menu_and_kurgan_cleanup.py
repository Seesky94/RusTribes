from pathlib import Path

text = Path("main.py").read_text(encoding="utf-8")
db_text = Path("db.py").read_text(encoding="utf-8")

# 1. Курган удаляется из разведанных после успешного старта экспедиции.
assert "await db.delete_discovery(discovery_id)" in text
assert "if discovery_id:" in text
# Удаление происходит после старта экспедиции и списания войска.
start = text.index("async def try_expedition")
end = text.index("async def maybe_expedition_report", start)
block = text[start:end]
assert block.index("await db.start_expedition") < block.index("await db.delete_discovery(discovery_id)")

# 2. «Текущие дела»: стройки из уровней, а не из исследований.
assert 'data.get("target_level") and data.get("ready_at")' in text
assert "🔨 {} → ур. {} — {}" in text
assert 'db.get_research(player["vk_id"])' in text

# 3. Экспедиции на курганы показываются все, с названием тира.
assert "await db.get_expeditions(player[\"vk_id\"])" in text
assert "⛏ Экспедиция: {} ({},{}) — {}" in text

# 4. Поход, разведка, патруль, шпионаж и караваны отображаются.
assert "⚔ Поход: {} на ({},{}) — {}" in text
assert "👁 Разведка ({},{}) — {}" in text
assert "🛡 Патруль ({},{}) — {}" in text
assert "🕵 Шпионаж ({},{}) — {}" in text
assert "🐎 Караван: {} → ({},{}) — {}" in text

# 5. В db есть чтение активных караванов.
assert "async def get_transfers(vk_from: int)" in db_text

print("КУРГАН-КЛИНИНГ И ТЕКУЩИЕ ДЕЛА: OK")
