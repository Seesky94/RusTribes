"""Профиль предупреждает о дефиците еды и жалования."""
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
    def __init__(self, vk_id):
        self.from_id = str(vk_id)
        self.answers = []

    async def answer(self, text, **kwargs):
        self.answers.append(text)


async def reset(vk):
    async with aiosqlite.connect(db.DB_PATH) as d:
        for t in ("players", "buildings", "armies", "sciences", "buffs"):
            await d.execute(f"DELETE FROM {t} WHERE vk_id=?", (vk,))
        await d.commit()


async def profile_text(vk):
    p = await db.get_player(vk)
    m = Msg(vk)
    await game_main.send_profile(m, dict(p))
    return " ".join(m.answers)


async def main():
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_profile_warnings.db")
    await db.init_db()
    va, vb = 999201, 999202
    await reset(va)
    await reset(vb)

    # 1. Огромная армия превышает урожай населения: предупреждения о еде и жаловании.
    # Население (220 жителей) даёт ~110 еды/ч; конница тратит 0.4 еды/ч на юнита.
    await db.create_player(va, "Голодный", "polyane")
    await db.set_coords(va, 40, 40)
    await db.add_army(va, "cavalry", 400)  # −160 еды/ч, −160 золота/ч > 110 еды/ч урожая
    text = await profile_text(va)
    assert "🍞 Еды не хватает" in text, text
    # Предупреждение говорит не только о дефиците, но и о цене недоплаты:
    # рать, которой не заплатили, расходится по верности (game/loyalty).
    assert "Жалование не покрывается" in text, text
    assert "войско начнёт уходить" in text, text
    print("1. профиль предупреждает о голоде и дезертирстве: OK")

    # 2. С мельницей и без армии предупреждений нет.
    await db.create_player(vb, "Сытый", "polyane")
    await db.set_coords(vb, 41, 41)
    await db.start_construction(vb, "melnica", 2, int(time.time()) - 1)
    await db.finish_constructions(vb, int(time.time()))
    text = await profile_text(vb)
    assert "Еды не хватает" not in text, text
    assert "Жалование не покрывается" not in text, text
    print("2. с мельницей и без армии предупреждений нет: OK")

    # 3. Купленный свиток отображается в профиле, а приход растёт на +30%.
    before = await profile_text(vb)
    await db.set_buff(vb, "harvest", int(time.time()) + 3600 * 5)
    text = await profile_text(vb)
    assert "📜 Свиток урожая" in text, text
    assert "Свитки: нет" not in text, text
    import re
    def grain_income(t):
        m = re.search(r"🌾 Еда: [\d.]+ \(\+([\d.]+)", t)
        return float(m.group(1)) if m else 0.0
    inc_before, inc_after = grain_income(before), grain_income(text)
    assert inc_after > inc_before * 1.25, (inc_before, inc_after)
    print("3. активный свиток виден в профиле, приход +30% ({} → {}): OK".format(inc_before, inc_after))

    # 4. Без свитков — строка «нет».
    await reset(vb)
    await db.create_player(vb, "Сытый", "polyane")
    await db.set_coords(vb, 41, 41)
    text = await profile_text(vb)
    assert "📜 Свитки: нет" in text, text
    print("4. без свитков — «нет»: OK")

    # 5. Оборона в профиле — тот же расчёт, что в карточке города: со стенами,
    #    снаряжением и чужим гарнизоном; раньше было голое войско.
    await reset(va)
    await db.create_player(va, "Оборонный", "polyane")
    await db.set_coords(va, 40, 40)
    await db.add_army(va, "melee", 300)
    alone = await profile_text(va)
    await db.add_garrison(vb, 40, 40, {"melee": 500})
    text = await profile_text(va)

    def defense_num(t):
        import re
        m = re.search(r"🛡 Оборона: (\d+)", t)
        return int(m.group(1)) if m else -1

    def attack_num(t):
        import re
        m = re.search(r"⚔ Сила атаки: (\d+)", t)
        return int(m.group(1)) if m else -1

    from game.raids import city_attack, city_defense
    city = await city_defense(va, 40, 40)
    assert defense_num(alone) > 0, alone
    assert defense_num(text) == city["power"], (text, city)
    assert defense_num(text) > defense_num(alone), (alone, text)
    assert attack_num(text) == (await city_attack(va))["power"], text
    print("5. оборона профиля = city_defense с чужой подмогой ({} → {}) "
          "и атака = city_attack ({}): OK".format(
              defense_num(alone), defense_num(text), attack_num(text)))

    await reset(va)
    await reset(vb)
    print("\nТЕСТ ПРЕДУПРЕЖДЕНИЙ ПРОФИЛЯ ПРОЙДЕН")


asyncio.run(main())
