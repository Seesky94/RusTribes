from pathlib import Path

# Функция сноса удалена из db-слоя.
source = Path("db_queries.py").read_text(encoding="utf-8")
assert "async def demolish_building" not in source, "demolish_building должна быть удалена"

# Кнопки сноса больше нет в карточке здания, есть объяснение, что снос убрали.
construction = Path("screens/construction.py").read_text(encoding="utf-8")
assert "🧱 Снести {}" not in construction, "кнопка сноса должна быть удалена"
assert "Снести здание нельзя" in construction

# Роутер: ветка сноса отвечает отказом, без вызовов сноса.
router = Path("screens/router.py").read_text(encoding="utf-8")
assert "demolish_building" not in router
assert "Снос зданий убрали" in router

# Мёртвая константа прорыва удалена из конфига.
config = Path("config.py").read_text(encoding="utf-8")
assert "DEMOLISH_SHARE_PER_BUILDING" not in config

print("Снос зданий удалён (кнопка, функция, константа): OK")
