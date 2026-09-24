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

    # 9. Подсказка бота вместо названия не годится — ни на одном из двух
    #    входов (команда «создать» и ввод имени отдельным сообщением).
    async def set_menu(value):
        async with aiosqlite.connect(db.DB_PATH) as d:
            await d.execute("UPDATE players SET menu=? WHERE vk_id=?", (value, vk))
            await d.commit()

    await set_menu("main")
    for hint in ("<название>", "Братчина", "Братчина Топоров"):
        out = await send(vk, "братчина создать " + hint)
        assert "подсказка бота" in out, (hint, out)
        assert await db.get_member_clan(vk) is None, hint
    # Живой случай: игрок прислал боту саму подсказку — она тоже не имя.
    await set_menu("clan:create")
    out = await send(vk, "Братчина создать <название>")
    assert "подсказка бота" in out, out
    assert await db.get_member_clan(vk) is None, out
    print("9. имя-подсказка бота не годится ни на одном входе: OK")

    # 9б. А если игрок в том же поле прислал команду с названием внутри,
    #     братчина всё же создаётся — названием становится само имя.
    out = await send(vk, "создать Дружина")
    clan = await db.get_member_clan(vk)
    assert clan and clan["name"] == "Дружина", (clan and clan["name"], out)
    await db.disband_clan(clan["id"])
    await set_menu("main")
    print("9б. команда в поле имени даёт название, а не отказ: OK")

    # 10. Занятое имя: чужую братчину повторить нельзя, даже другим регистром.
    vb = 999922
    await db.create_player(vb, "Сосед", "slovene")
    await db.set_coords(vb, 55, 55)
    await send(vb, "братчина создать Ратники")
    out = await send(vk, "братчина создать ратники")
    assert "уже есть" in out, out
    assert await db.get_member_clan(vk) is None, out
    print("10. имя занятой братчины не повторяется (даже регистром): OK")

    # 11. Переименование под тот же запрет, а уже созданные братчины — целы:
    #     братчину с техническим именем в базу вписали руками (как она и живёт
    #     на сервере), и никто её задним числом не трогает.
    vc = 999923
    await db.create_player(vc, "Старейшина", "krivichi")
    await db.set_coords(vc, 60, 60)
    tech_clan = await db.create_clan(vc, "Братчина создать <название>")
    assert tech_clan is not None
    kept = await db.get_member_clan(vc)
    assert kept and kept["name"] == "Братчина создать <название>", kept["name"]
    out = await send(vk, "братчина создать Братчина создать <название>")
    assert "подсказка бота" in out, out

    # Переименовать в подсказку — отказ, и серебро казны не тратится.
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("UPDATE clans SET silver = 50 WHERE leader_vk_id=?", (vb,))
        await d.commit()
    clan_vb = await db.get_member_clan(vb)
    out = await send(vb, "братчина переименовать Братчина")
    assert "подсказка бота" in out, out
    # Переименовать в чужое имя — тоже отказ.
    out = await send(vb, "братчина переименовать Братчина создать <название>")
    assert "подсказка бота" in out, out
    clan_vb = await db.get_clan(clan_vb["id"])
    assert clan_vb["name"] == "Ратники", clan_vb["name"]
    assert int(clan_vb["silver"]) == 50, dict(clan_vb)
    print("11. переименование под тот же запрет, казна цела, живые братчины не тронуты: OK")

    print("\nТЕСТ СОЗДАНИЯ БРАТЧИНЫ ПРОЙДЕН")


asyncio.run(main())