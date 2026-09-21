"""Экран «Армия»: что стоит в городе и какая подмога к нему пришла.

Раньше экран показывал только сумму («Воинов дома: 2060») и строку про войско
вне города: игрок не видел ни состава своей рати, ни присланной подмоги — хотя
чужие гарнизоны в городе держат оборону вместе с его войском.
"""
import asyncio
import os
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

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
    return "\n".join(m.answers)


def defense_num(text: str) -> int:
    """«🛡 Оборона: 12345 (с подмогой)» → 12345 (иначе −1)."""
    import re
    m = re.search(r"🛡 Оборона: (\d+)", text)
    return int(m.group(1)) if m else -1


def attack_num(text: str) -> int:
    """«⚔ Сила атаки: 12345 | …» → 12345 (иначе −1)."""
    import re
    m = re.search(r"⚔ Сила атаки: (\d+)", text)
    return int(m.group(1)) if m else -1


async def main():
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "army_home.db")
    await db.init_db()
    me, ally, other, stranger = 7711, 7712, 7713, 7714
    for vk, name in ((me, "Хозяин"), (ally, "Илья"), (other, "Гридь"), (stranger, "Чужак")):
        await db.create_player(vk, name, "polyane")
    await db.set_coords(me, 60, 60)
    for vk, x in ((ally, 61), (other, 62), (stranger, 63)):
        await db.set_coords(vk, x, 60)

    # 1. Состав города виден: строй и тыл отдельными строками, в порядке родов,
    # и каждое усиление — своим столбиком (одной строкой они уезжали вправо).
    await db.set_army(me, {"melee": 1500, "cavalry": 240, "carrier": 300, "healer": 20})
    out = await send(me, "армия")
    assert "🏠 В городе:\n  • Пехота ×1500\n  • Конница ×240" in out, out
    assert "🎒 Обоз и тыл:\n  • Обозники ×300\n  • Целители ×20" in out, out
    assert "Воинов дома: 2060" in out, out
    # Числа сводки — каждое своей строкой, а не через разделитель.
    assert "⚔ Сила атаки: {}\n".format(attack_num(out)) in out, out
    assert "🛡 Оборона: {} ".format(defense_num(out)) in out or \
        "🛡 Оборона: {}\n".format(defense_num(out)) in out, out
    assert "Подмога" not in out, "подмоги нет — и строки быть не должно"
    # Оборона — тем же числом, что и карточка города, и без пометки о подмоге.
    from game.raids import city_attack, city_defense
    city = await city_defense(me, 60, 60)
    assert defense_num(out) == city["power"], (out, city)
    assert "(с подмогой)" not in out, out
    # Атака — тоже боевым расчётом, со снаряжением, а не голой мерой.
    atk = await city_attack(me)
    assert attack_num(out) == atk["power"], (out, atk)
    print("1. состав города показан по родам, строки подмоги нет: OK")

    # 1b. Усиления в ударе: артефакт поднимает «Силу атаки» без роста войска.
    before_atk = attack_num(out)
    await db.add_artefact(me, "mech_askolda", 5)
    out_buffed = await send(me, "армия")
    assert attack_num(out_buffed) > before_atk, (before_atk, out_buffed)
    assert "Воинов дома: 2060" in out_buffed, "войско не менялось — растёт только удар"
    assert attack_num(out_buffed) == (await city_attack(me))["power"], out_buffed
    print("1b. артефакт поднял «Силу атаки» ({} → {}): OK".format(before_atk, attack_num(out_buffed)))

    # 2. Пустой город говорит об этом прямо, а не молчит.
    await db.set_army(me, {})
    out = await send(me, "армия")
    assert "🏠 В городе:\n  • боевого войска нет" in out, out
    assert "🎒 Обоз и тыл" not in out, "нет тыла — нет и строки"
    print("2. пустой город честно об этом пишет: OK")

    # 3. Подмога, дошедшая до города, видна с составом и не идёт в мои числа.
    await db.set_army(me, {"melee": 100})
    await db.add_garrison(ally, 60, 60, {"melee": 200, "ranged": 50})
    out = await send(me, "армия")
    assert "🛡 Подмога от «Илья»:\n  • Пехота ×200\n  • Стрелки ×50" in out, out
    assert "Воинов дома: 100" in out, "чужая подмога не должна считаться моим войском"
    # Подмога входит в оборону: число растёт и помечено, а своё войско — нет.
    city = await city_defense(me, 60, 60)
    assert city["help_warriors"] == 250, city
    assert defense_num(out) == city["power"], (out, city)
    assert "(с подмогой)" in out, out
    print("3. дошедшая подмога видна с составом и учтена в обороне: OK")

    # 4. Идущая подмога видна со сроком прихода.
    eta = int(time.time()) + 600
    await db.start_march(other, 60, 60, {"melee": 100}, eta,
                         kind="reinforce", target_kind="city", target_id=me)
    out = await send(me, "армия")
    # Точная секунда зависит от момента замера — сверяем состав и подпись срока.
    assert "🛡 Идёт подмога от «Гридь»:\n  • Пехота ×100\n   прибудет через " in out, out
    assert "мин " in out, out
    print("4. идущая подмога видна со сроком: OK")

    # 5. Подмога, идущая в чужой город, и мой же гарнизон в своём — не подмога.
    await db.start_march(stranger, 63, 60, {"melee": 999}, eta,
                         kind="reinforce", target_kind="city", target_id=stranger)
    await db.add_garrison(me, 60, 60, {"melee": 7})
    out = await send(me, "армия")
    assert "Чужак" not in out, "подмога чужому городу не наша забота"
    assert "Хозяин" not in out, "свой же гарнизон подмогой не подписываем"
    assert "🚩 В походах, экспедициях и гарнизонах:\n  • Пехота ×7" in out, out
    print("5. чужая подмога и свой гарнизон в подмогу не попали: OK")

    # 5b. Очередь найма видна прямо на сводке: игрок не должен ждать вслепую,
    # пока найм дойдёт, — а видеть его можно было только в «Найме».
    assert "⏳ Найм" not in out, "без очереди строки быть не должно"
    await db.start_training(me, "melee", 50, int(time.time()) + 90)
    out = await send(me, "армия")
    assert "⏳ Найм:\n  • Пехота ×50 — " in out, out
    await db.start_training(me, "ranged", 20, int(time.time()) + 600)
    out = await send(me, "армия")
    assert "⏳ Найм:\n  • Пехота ×50 — " in out, out
    assert "  • Стрелки ×20 — " in out, out
    print("5b. очередь найма видна на сводке: OK")

    # 6. Двое помощников — две строки, и каждая со своим составом.
    await db.add_garrison(other, 60, 60, {"cavalry": 30})
    out = await send(me, "армия")
    assert "🛡 Подмога от «Илья»:\n  • Пехота ×200\n  • Стрелки ×50" in out, out
    assert "🛡 Подмога от «Гридь»:\n  • Конница ×30" in out, out
    print("6. подмога от двух игроков — двумя строками: OK")

    # 7. Жалование — тем же столбиком, что и всё остальное.
    await db.set_army(me, {"melee": 100})
    out = await send(me, "армия")
    money = out.split("💰 Жалование:", 1)[1].split("\n\n", 1)[0]
    assert money.count("\n  • ") == 2 and ", " not in money, money
    print("7. столбики сводки, состава, тыла и жалования: OK")

    print("\nТЕСТ ЭКРАНА АРМИИ ПРОЙДЕН")


asyncio.run(main())
