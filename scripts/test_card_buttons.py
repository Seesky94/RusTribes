"""Короткие кнопки с карточек работают через реальный роутер:
«🚩 Отправить отряд» с кургана, «🛡 Подмога» с города,
«🛡 Отправить гарнизон» / «🛡 Гарнизон всей армией» / «🏠 Вернуть гарнизон»
с владения — ни одна не выкидывает на главный экран."""
import asyncio
import os
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import aiosqlite

import db
import main as m


class Msg:
    def __init__(self, vk_id, text=""):
        self.from_id = str(vk_id)
        self.text = text
        self.answers = []

    async def answer(self, text, **kwargs):
        self.answers.append(text)


async def send(vk, text):
    msg = Msg(vk, text)
    await m.route_message(msg)
    return " ".join(msg.answers)


async def resolve_marches(vk):
    """Как march_sweeper: завершить походы и разместить гарнизоны владений."""
    for mm in await db.finish_marches_due(int(time.time()) + 3600):
        if mm.get("kind") == "estate_garrison":
            estate = await db.get_estate_at(mm["x"], mm["y"])
            if estate and estate.get("vk_id") == mm["vk_id"]:
                await db.add_garrison(mm["vk_id"], mm["x"], mm["y"], mm["army"])
            else:
                for slot, count in mm["army"].items():
                    await db.add_army(mm["vk_id"], slot, count)


async def reset(vk):
    async with aiosqlite.connect(db.DB_PATH) as d:
        for t in ("players", "buildings", "armies", "sciences", "discoveries",
                  "estates", "expeditions", "marches", "buffs",
                  "notifications", "scouts", "patrols"):
            await d.execute(f"DELETE FROM {t} WHERE vk_id=?", (vk,))
        await d.execute("DELETE FROM garrisons WHERE owner_vk_id=?", (vk,))
        await d.commit()


async def main():
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_card_buttons.db")
    await db.init_db()
    vk, tvk = 999801, 999802
    await reset(vk)
    await reset(tvk)
    await db.create_player(vk, "Тест", "polyane")
    await db.create_player(tvk, "Враг", "krivichi")
    await db.set_coords(vk, 50, 50)
    await db.set_coords(tvk, 52, 52)
    await db.save_resources(vk, {"gold": 10 ** 6, "wood": 10 ** 6, "grain": 10 ** 6,
                                 "stone": 10 ** 6, "iron": 10 ** 6, "silver": 10})
    await db.add_army(vk, "melee", 60)
    await db.add_army(vk, "carrier", 30)
    await db.add_estate(vk, "kop", 1, 54, 54, int(time.time()) + 86400)
    await db.add_discovery(vk, 56, 56, 1)

    # --- 1. Курган: карточка → «🚩 Отправить отряд X Y» → экспедиция.
    out = await send(vk, "⛏ Курган ур.1 56 56")
    assert "Мелкий курган" in out and "Минимум воинов" in out, out
    out = await send(vk, "🚩 Отправить отряд 56 56")
    assert "выступил к кургану" in out and "В городе осталось" in out, out
    exp = await db.get_expedition(vk)
    assert exp and exp["x"] == 56 and exp["y"] == 56, exp
    # Свою находку кургана прячем сразу после отправки: второй раз на неё
    # не выйти, а у других игроков насыпь остаётся до их собственного боя.
    disc = await db.get_discoveries(vk)
    assert not any(int(d["x"]) == 56 and int(d["y"]) == 56 for d in disc), "курган скрыт из списка отправителя"
    print("1. курган → «🚩 Отправить отряд» → экспедиция стартовала, курган скрыт: OK")

    # --- 2. Город: карточка → «🛡 Подмога X Y» → состав → всей армией → поход.
    out = await send(vk, "🏰 Город (52;52)")
    assert "Выбери действие" in out and "Амбары" in out, out
    assert "(оценка)" not in out, out       # слово само говорит, что это дозор
    out = await send(vk, "🛡 Подмога 52 52")
    assert "Подмога «" in out and "Состав:" in out, out
    out = await send(vk, "🛡 Подмога всей армией 52 52")
    assert "подмога" in out.lower() or "выступил" in out.lower() or "отряд" in out.lower(), out
    march = await db.get_march(vk)
    assert march and march["kind"] == "reinforce" and march["x"] == 52 and march["y"] == 52, march
    print("2. город → «🛡 Подмога» → состав → всей армией → поход подмоги: OK")
    await resolve_marches(vk)
    # Подмога увела всю армию — пополняем для гарнизонных шагов.
    await db.add_army(vk, "melee", 60)
    await db.add_army(vk, "carrier", 30)

    # --- 3. Владение: карточка → гарнизон по составу → всей армией → возврат.
    out = await send(vk, "🏞 Копи ур.1 54 54")
    assert "🏞 Копи" in out and "Гарнизон" in out and "уровень" not in out, out
    out = await send(vk, "🛡 Отправить гарнизон 54 54")
    # Выбор состава — с готовым гарнизоном и форматом, а не пустой строкой.
    assert "Пойдёт гарнизон" in out and "Формат: «гарнизон 54 54" in out, out
    out = await send(vk, "гарнизон 54 54 пехота 5 обозники 2")
    assert "Гарнизон выступил" in out, out
    march = await db.get_march(vk)
    assert march and march["kind"] == "estate_garrison" and march["x"] == 54 and march["y"] == 54, march
    print("3. владение → «🛡 Отправить гарнизон» → состав → поход: OK")
    await resolve_marches(vk)

    # Гарнизон по составу прибыл → размещён → «🏠 Вернуть гарнизон» возвращает.
    for mm in await db.get_garrisons_at(54, 54):
        if mm["owner_vk_id"] == vk:
            break
    else:
        raise AssertionError("гарнизон не размещён во владении")
    out = await send(vk, "🏠 Вернуть гарнизон")
    assert "Гарнизоны возвращены" in out and "воинов" in out, out
    print("4. «🏠 Вернуть гарнизон» возвращает размещённый гарнизон: OK")

    # --- 5. Снова гарнизон, но «🛡 Гарнизон всей армией X Y».
    await db.add_army(vk, "melee", 60)
    await db.add_army(vk, "carrier", 30)
    out = await send(vk, "🏞 Копи ур.1 54 54")
    out = await send(vk, "🛡 Гарнизон всей армией 54 54")
    assert "Гарнизон выступил" in out, out
    march = await db.get_march(vk)
    assert march and march["kind"] == "estate_garrison" and sum(march["army"].values()) > 0, march
    print("5. «🛡 Гарнизон всей армией» → поход всей армией: OK")

    await reset(vk)
    await reset(tvk)
    print("\nТЕСТ КНОПОК КАРТОЧЕК ПРОЙДЕН")


asyncio.run(main())
