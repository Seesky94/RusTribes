def route(text):
    p = text.lower().split()
    if p[0] == "🚩":
        return p[0], int(p[3]), int(p[4])
    if p[0] == "⚔":
        return p[0], int(p[3]), int(p[4])
    raise ValueError(text)

assert route("🚩 Отправить отряд 30 111") == ("🚩", 30, 111)
assert route("⚔ Всей армией 30 111") == ("⚔", 30, 111)
print("Маршруты кнопок экспедиции: OK")
