"""«Назад» из объектов карты возвращает на предыдущий экран (тот же кадр),
а не зацикливается: город → карта, планировщик → город, состав → планировщик,
владение → карта, захват → карточка владения, курган → карта."""
import asyncio
import os
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import aiosqlite

import db
import main as game_main


class Msg:
    def __init__(self, vk_id, text=""):
        self.from_id = str(vk_id)
        self.text = text
        self.answers = []

    async def answer(self, text, **kwargs):
        self.answers.append(text)


async def send(vk, text):
    m = Msg(vk, text)
    await game_main.route_message(m)
    return " ".join(m.answers)


async def reset(vk):
    async with aiosqlite.connect(db.DB_PATH) as d:
        for t in ("players", "buildings", "armies", "sciences", "researches",
                  "discoveries", "estates", "buffs"):
            await d.execute(f"DELETE FROM {t} WHERE vk_id=?", (vk,))
        await d.execute("DELETE FROM garrisons WHERE owner_vk_id=?", (vk,))
        await d.commit()


async def menu_of(vk):
    p = await db.get_player(vk)
    return p["menu"] if p else None


async def main():
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_back.db")
    await db.init_db()
    vk, tvk = 999601, 999602
    await reset(vk)
    await reset(tvk)
    await db.create_player(vk, "Тест", "polyane")
    await db.create_player(tvk, "Враг", "krivichi")
    await db.set_coords(vk, 60, 60)
    await db.set_coords(tvk, 62, 62)
    # Щит молодого города проверяется отдельно; здесь нужна обычная навигация.
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("UPDATE players SET created_at=datetime('now','-3 days') WHERE vk_id=?", (tvk,))
        await d.commit()
    await db.add_estate(tvk, "kop", 1, 64, 64, int(time.time()) + 86400)
    await db.add_discovery(vk, 66, 66, 1)

    # --- A. Карта → карточка города → «Назад» → тот же кадр карты.
    out = await send(vk, "Карта")
    assert "Карта мира" in out and "участок 60–69" in out, out
    assert (await menu_of(vk)) == "map:60:60", await menu_of(vk)
    out = await send(vk, "🏰 Город (62;62)")
    assert "Выбери действие" in out, out
    assert (await menu_of(vk)) == "city:62:62:map=60:60", await menu_of(vk)
    out = await send(vk, "Назад")
    assert "Карта мира" in out and "участок 60–69" in out and "Выбери действие" not in out, out
    print("A. город → «Назад» → карта (тот же кадр): OK")

    # --- B. Карточка города → планировщик атаки → «Назад» → карточка города.
    out = await send(vk, "🏰 Город (62;62)")
    out = await send(vk, "⚔ Атаковать 62 62")
    assert "⚔ Цель:" in out, out
    assert (await menu_of(vk)) == "attackplan:62:62:map=60:60", await menu_of(vk)
    out = await send(vk, "Назад")
    assert "Выбери действие" in out, out
    assert (await menu_of(vk)) == "city:62:62:map=60:60", await menu_of(vk)
    print("B. планировщик → «Назад» → карточка города: OK")

    # --- C. Планировщик → состав похода → «Назад» → планировщик → город → карта.
    out = await send(vk, "⚔ Атаковать 62 62")
    out = await send(vk, "💰 Грабёж 62 62")
    # Экран состава подписывает, как набрать отряд текстом (23.09); сама
    # подсказка про кнопку «всей армией» из текстов убрана.
    assert "Состав текстом" in out, out
    assert (await menu_of(vk)).startswith("attackcompose:62:62:rob"), await menu_of(vk)
    out = await send(vk, "Назад")
    assert "⚔ Цель:" in out, out
    out = await send(vk, "Назад")
    assert "Выбери действие" in out, out
    out = await send(vk, "Назад")
    assert "Карта мира" in out and "участок 60–69" in out, out
    print("C. состав → планировщик → город → карта: OK")

    # --- D. Владение: карточка → захват → «Назад» → карточка → «Назад» → карта.
    out = await send(vk, "🏞 Копи ур.1 64 64")
    assert "🏞 Копи" in out and "уровень" not in out, out
    assert (await menu_of(vk)) == "estate:64:64:map=60:60", await menu_of(vk)
    out = await send(vk, "⚔ Атаковать владение 64 64")
    assert "Захват владения" in out, out
    assert (await menu_of(vk)) == "estatecap:64:64:map=60:60", await menu_of(vk)
    out = await send(vk, "Назад")
    assert "🏞 Копи" in out and "уровень" not in out, out
    out = await send(vk, "Назад")
    assert "Карта мира" in out and "участок 60–69" in out, out
    print("D. владение → захват → «Назад» → карточка → карта: OK")

    # --- E. Курган: карточка → «Назад» → тот же кадр карты.
    out = await send(vk, "⛏ Курган ур.1 66 66")
    assert "Мелкий курган" in out and "Охрана" in out, out
    assert (await menu_of(vk)) == "kurgan:66:66:map:map=60:60", await menu_of(vk)
    out = await send(vk, "Назад")
    assert "Карта мира" in out and "участок 60–69" in out, out
    print("E. курган → «Назад» → карта (тот же кадр): OK")

    # --- F. Архикурган: карточка → «Назад» → тот же кадр карты, а не меню.
    from game.archkurgan import ARCHKURGAN_X, ARCHKURGAN_Y, ArchkurganState
    now = time.time()
    await db.set_arch_kurgan_state(ArchkurganState(spawn_time=now - 86400).__dict__)
    out = await send(vk, "💀 Архикурган")
    assert "Архикурган" in out, out
    assert (await menu_of(vk)) == "archkurgan:map=60:60", await menu_of(vk)
    out = await send(vk, "Назад")
    assert "Карта мира" in out and "участок 60–69" in out, out
    print("F. архикурган → «Назад» → карта (тот же кадр): OK")


if __name__ == "__main__":
    asyncio.run(main())
    print("Все проверки «Назад» зелёные.")
