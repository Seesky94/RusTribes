"""Разведка и патруль быстрые (активный фарм курганов), а патруль
дополнительно даёт случайные находки: клад, припасы или железо со старой
ладьи. Серебра в находках нет — оно идёт только с соляных промыслов."""
import asyncio
import os
import random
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


async def reset(vk):
    async with aiosqlite.connect(db.DB_PATH) as d:
        for t in ("players", "buildings", "armies", "sciences", "scouts",
                  "patrols", "buffs", "notifications"):
            await d.execute(f"DELETE FROM {t} WHERE vk_id=?", (vk,))
        await d.commit()


async def build_guild(vk, level):
    await db.start_construction(vk, "scout_guild", level, int(time.time()) - 1)
    await db.finish_constructions(vk, int(time.time()))


async def clear_field(vk):
    """Снять активные вылазки (готовы в будущем — finish_* их не тронет)."""
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("DELETE FROM scouts WHERE vk_id=?", (vk,))
        await d.execute("DELETE FROM patrols WHERE vk_id=?", (vk,))
        await d.commit()


async def main():
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_patrol_speed.db")
    await db.init_db()
    vk = 999701
    await reset(vk)
    await db.create_player(vk, "Тест", "polyane")
    await db.set_coords(vk, 50, 50)

    # 1. Гильдия разведчиков 1 ур. — основа всех вылазок.
    await build_guild(vk, 1)

    # 2. Разведка точки: 10 клеток — не дольше ~4 минут (было 10+ минут).
    out = await send(vk, "разведка 60 60")
    assert "вернутся через" in out, out
    scout = await db.get_scout(vk)
    assert scout and scout["ready_at"] - int(time.time()) <= 240, scout
    await clear_field(vk)
    print("1. разведка точки быстрая (≤4 мин на 10 клеток): OK")

    # 3. Патруль 1 ур. гильдии (радиус 5) — не дольше 3 минут.
    out = await send(vk, "Исследовать")
    assert "Патруль вышел" in out and "радиус 5" in out, out
    patrol = await db.get_patrol(vk)
    assert patrol and patrol["ready_at"] - int(time.time()) <= 180, patrol
    print("2. патруль 1 ур. (радиус 5) ≤3 мин:", out[-80:])

    # 4. Патруль 5 ур. гильдии (радиус 30) — под потолком 30 минут.
    await clear_field(vk)
    await build_guild(vk, 5)
    out = await send(vk, "Исследовать")
    assert "Патруль вышел" in out and "радиус 30" in out, out
    patrol = await db.get_patrol(vk)
    assert patrol and patrol["ready_at"] - int(time.time()) <= 1800, patrol
    print("3. патруль 5 ур. (радиус 30) ≤30 мин:", out[-80:])

    # 5. Курганы: 30×30 (49 локаций) — 6–12 штук, потолок 20 (было 126).
    random.seed(5)
    locs30 = [(lx, ly) for lx in range(20, 90, 10) for ly in range(20, 90, 10)]
    n = await m._patrol_kurgans(vk, locs30, 50, 50)
    assert 6 <= n <= 20, n
    assert (await db.get_discoveries(vk)).__len__() == n
    print("5. курганов за 30×30:", n, "(цель 6–12, потолок 20): OK")
    await clear_field(vk)
    random.seed(5)
    n2 = await m._patrol_kurgans(vk, [(45, 45), (55, 55), (45, 55), (55, 45)], 50, 50)
    assert n2 <= 2, n2
    print("6. курганов за радиус 5 (4 локации):", n2, "(1–2): OK")

    # 7. Находки патруля: максимум 3 за вылазку, добыча начисляется.
    await clear_field(vk)
    p = dict(await db.get_player(vk))
    silver_before = int(p.get("silver") or 0)
    before = sum(int(p.get(r) or 0) for r in ("gold", "wood", "stone", "iron"))
    random.seed(7)
    finds, _left = await m._patrol_finds(vk, [(i * 10, i * 10) for i in range(30)])
    assert len(finds) <= 3, finds
    assert finds, "при 30 локациях патруль почти наверняка что-то находит"
    for line in finds:
        assert " +" in line, line
    # Серебра в находках нет: оно идёт только с соляных промыслов (21.09).
    for line in finds:
        assert "серебро" not in line.lower(), line
        if "ладью" in line or "ладья" in line:
            assert "Железо" in line, line
    for line in finds:
        if "золото +" in line.lower():
            amount = int(line.rsplit("+", 1)[1])
            assert 80 <= amount <= 220, line
    p = dict(await db.get_player(vk))
    after = sum(int(p.get(r) or 0) for r in ("gold", "wood", "stone", "iron"))
    assert after > before, (before, after)
    assert int(p.get("silver") or 0) == silver_before, "патруль принёс серебро"
    print("7. находки патруля (≤3, добыча начислена, без серебра):", finds)

    # 8. Лимит активных курганов: старые находки сверх лимита срезаются.
    async with aiosqlite.connect(db.DB_PATH) as d:
        for i in range(45):
            await d.execute(
                "INSERT INTO discoveries (vk_id, x, y, tier) VALUES (?,?,?,?)",
                (vk, 300 + i % 50, 300 + (i // 50), 1))
        await d.commit()
    random.seed(2)
    await m._patrol_kurgans(vk, [(i * 10, i * 10) for i in range(5)], 50, 50)
    total = len(await db.get_discoveries(vk))
    assert total == m.config.MAX_ACTIVE_KURGANS, total
    print("8. лимит курганов:", total, "(старые находки срезаны до 40): OK")

    await reset(vk)
    print("\nТЕСТ СКОРОСТИ РАЗВЕДКИ ПРОЙДЕН")


asyncio.run(main())
