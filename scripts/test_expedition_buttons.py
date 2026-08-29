def coords(text):
    p = text.lower().split()
    if p[:3] == ["🚩", "отправить", "отряд"]:
        return int(p[3]), int(p[4])
    if p[:2] == ["⚔", "всей"] and p[2] == "армией":
        return int(p[3]), int(p[4])
    raise ValueError(text)

assert coords("🚩 Отправить отряд 30 111") == (30, 111)
assert coords("⚔ Всей армией 30 111") == (30, 111)
print("Кнопки экспедиции: OK")
