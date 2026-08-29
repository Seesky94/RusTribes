def parse_kurgan_button(text):
    parts = text.strip().lower().split()
    if len(parts) == 5 and parts[0] == "⛏" and parts[1] == "курган" and parts[2].startswith("ур."):
        return int(parts[3]), int(parts[4])
    raise ValueError(text)

assert parse_kurgan_button("⛏ Курган ур.2 29 109") == (29, 109)
print("Кнопка кургана с уровнем: OK")
