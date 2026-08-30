"""Создание братчины: кнопка «Создать братчину» → ввод названия отдельным
сообщением (раньше «Тестилка» после подсказки отвечало «Не понял команду»)."""
import asyncio
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import aiosqlite

import db
import main as M


class Msg:
    def __init__(self, vk_id, text=""):
        self.from_id = str(vk_id)
        self.text = text
        self.answers = []

    async def answer(self, text, **kwargs):
        self.answers.append(text)


async def send(vk, text):
    msg = Msg(vk, text)
    await M.route_message(msg)
    return " \n".join(msg.answers)


async def reset(vk):
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("DELETE FROM clans WHERE leader_vk_id=?", (vk,))
        await d.execute("DELETE FROM clan_members WHERE vk_id=?", (vk,))
        await d.commit()


async def main():
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_clan_create.db")
    await db.init_db()
    vk = 999921
    await reset(vk)
    await db.create_player(vk, "Основатель", "polyane")
    await db.set_coords(vk, 50, 50)
    player = dict(await db.get_player(vk))

    out = await send(vk, "Братчина")
    assert "Ты пока не в братчине" in out, out
    print("1. открыли братчину без клана:", out.splitlines()[-1][:40])

    out = await send(vk, "братчина создать")
    assert "Напиши название братчины" in out, out
    p = await db.get_player(vk)
    assert p["menu"] in ("clan:create", "input:clan_name"), p["menu"]
    print("2. после «братчина создать» — ждём имя, меню clan:create: OK")

    out = await send(vk, "Тестилка")
    clan = await db.get_member_clan(vk)
    assert clan and clan["name"] == "Тестилка", clan
    p = await db.get_player(vk)
    assert p["menu"] == "clan:main", p["menu"]
    assert "Братчина «Тестилка»" in out
    print("3. имя «Тестилка» создало братчину, меню clan:main: OK")

    # Кнопка «Назад» из режима ввода имени ведёт обратно в меню братчины.
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("UPDATE players SET menu='clan:create' WHERE vk_id=?", (vk,))
        await d.commit()
    out = await send(vk, "Назад")
    p = await db.get_player(vk)
    assert p["menu"] == "clan:main", p["menu"]
    assert "Братчина «Тестилка»" in out
    print("4. «Назад» из ввода имени ведёт обратно в меню братчины: OK")

    await reset(vk)

    # Регрессия: осиротевший ряд clan_members (клана уже нет, а членство осталось)
    # раньше ронял create_clan из-за UNIQUE constraint failed: clan_members.vk_id.
    async with aiosqlite.connect(db.DB_PATH) as d:
        row_factory = d.row_factory
        d.row_factory = aiosqlite.Row
        # вставляем членство на несуществующий клан — имитация битого хвоста
        cur = await d.execute("INSERT INTO clans (name, leader_vk_id) VALUES ('мёртвая', 0)")
        ghost_clan = cur.lastrowid
        await d.execute("DELETE FROM clans WHERE id=?", (ghost_clan,))
        await d.execute("INSERT INTO clan_members (vk_id, clan_id, role) VALUES (?, ?, 'member')", (vk, ghost_clan))
        await d.commit()
        d.row_factory = row_factory
    out = await send(vk, "братчина создать НоваяТвердыня")
    clan = await db.get_member_clan(vk)
    assert clan and clan["name"] == "НоваяТвердыня", clan
    print("5. создание при осиротевшем членстве — больше не падает: OK")

    # Игрок без валидного клана, но с «битым» членством (ссылка на удалённый клан).
    await db.leave_clan(vk)
    async with aiosqlite.connect(db.DB_PATH) as d:
        cur = await d.execute("INSERT INTO clans (name, leader_vk_id) VALUES ('призрак', 0)")
        ghost = cur.lastrowid
        await d.execute("DELETE FROM clans WHERE id=?", (ghost,))
        await d.execute("INSERT INTO clan_members (vk_id, clan_id, role) VALUES (?, ?, 'member')", (vk, ghost))
        await d.commit()
    out = await send(vk, "Братчина")
    assert "повреждённые записи" in out, out
    p = await db.get_player(vk)
    assert p["menu"] == "clan:main", p["menu"]
    print("6. карточка «не в братчине» предупреждает о битых членствах: OK")

    out = await send(vk, "Починить членства")
    assert await db.count_orphan_memberships(vk) == 0
    p = await db.get_player(vk)
    assert p["menu"] == "clan:main", p["menu"]
    print("7. кнопка «Починить членства» очищает их и остаётся в меню: OK")

    # Глобальная автозащита: init_db / cleanup_all_orphan_memberships чистят
    # битые членства по всей БД, чтобы они не накапливались.
    await db.leave_clan(vk)
    async with aiosqlite.connect(db.DB_PATH) as d:
        cur = await d.execute("INSERT INTO clans (name, leader_vk_id) VALUES ('фантом', 0)")
        fg = cur.lastrowid
        await d.execute("DELETE FROM clans WHERE id=?", (fg,))
        await d.execute("INSERT INTO clan_members (vk_id, clan_id, role) VALUES (?, ?, 'member')", (vk, fg))
        await d.commit()
    assert await db.count_orphan_memberships(vk) == 1
    removed = await db.cleanup_all_orphan_memberships()
    assert removed >= 1
    assert await db.count_orphan_memberships(vk) == 0
    print("8. глобальная очистка битых членств по всей БД: OK")

    print("\nТЕСТ СОЗДАНИЯ БРАТЧИНЫ ПРОЙДЕН")


asyncio.run(main())