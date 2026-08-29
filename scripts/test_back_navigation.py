from pathlib import Path

text = Path("main.py").read_text(encoding="utf-8")

# Карточка кургана из списка курганов возвращает в список, а не на карту.
assert "if \":kurgans\" in menu:" in text
assert "await send_kurgans_menu(message, player)" in text

# Карточка юнита возвращает в армию, а не в строительство.
assert "elif menu.startswith(\"unit:\"):" in text
assert "await send_army_menu(message, player)" in text

# Здание возвращает в свою категорию строительства.
assert "elif menu.startswith(\"building:\"):" in text
assert "menu.split(\":cat=\", 1)[1] if \":cat=\" in menu else None" in text
assert "await send_build_category(message, player, cat)" in text

# Экраны, открытые с главной, возвращают на главную.
assert "elif menu in (\"army\", \"research\", \"market\", \"estates\", \"tasks\"):" in text
assert "await show_main_menu(message, player)" in text

# Список курганов возвращает на карту.
assert "elif menu == \"kurgans\":" in text

# show_kurgan_card запоминает источник: :kurgans из списка, иначе :map.
assert "\"kurgan:{}:{}:{}\".format(x, y, back if back == \"kurgans\" else \"map\")" in text

print("ИЕРАРХИЯ КНОПКИ НАЗАД: OK")
