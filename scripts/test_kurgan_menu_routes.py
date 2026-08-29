import re

BUTTON = "⛏ Царский курган ур.3 (34;112)"
parts = BUTTON.split()
assert parts[0] == "⛏"
assert parts[-1] == "(34;112)"
x, y = map(int, parts[-1].strip("()").split(";"))
assert (x, y) == (34, 112)

for text in ("🚩 Отправить отряд 34 112", "⚔ Всей армией 34 112"):
    assert re.search(r"\d+\s+\d+$", text)
print("МЕНЮ КУРГАНОВ И ЭКСПЕДИЦИИ: OK")
