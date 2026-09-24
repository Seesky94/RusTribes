import asyncio
import json
import tempfile
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import aiosqlite

import db
import main as game_main


class Msg:
    def __init__(self, vk_id, text):
        self.from_id = str(vk_id)
        self.text = text
        self.answers = []
        self.keyboards = []

    async def answer(self, text, **kwargs):
        self.answers.append(text)
        self.keyboards.append(kwargs.get("keyboard") or "")


async def reset(vks):
    async with aiosqlite.connect(db.DB_PATH) as d:
        for t in ("players", "buildings", "armies", "sciences", "clan_members"):
            for vk in vks:
                await d.execute(f"DELETE FROM {t} WHERE vk_id=?", (vk,))
        await d.execute("DELETE FROM clans")
        await d.execute("DELETE FROM clan_diplomacy")
        await d.execute("DELETE FROM notifications")
        await d.commit()


async def send(vk, text):
    m = Msg(vk, text)
    await game_main.route_message(m)
    return " ".join(m.answers)


def _kb_labels(keyboards):
    """Подписи кнопок из всех присланных клавиатур (не распарсилось — пропуск)."""
    labels = []
    for kb in keyboards:
        if not kb:
            continue
        try:
            for row in json.loads(kb).get("buttons", []):
                labels.extend(btn.get("action", {}).get("label", "") for btn in row)
        except Exception:
            continue
    return labels


async def main():
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_clan_screens.db")
    await db.init_db()
    va, vb, vc = 999071, 999072, 999073
    await reset([va, vb, vc])
    await db.create_player(va, "Глава", "polyane")
    await db.create_player(vb, "Воин", "polyane")
    await db.create_player(vc, "Сосед", "slovene")
    await db.set_coords(va, 20, 20)
    await db.set_coords(vb, 22, 22)
    await db.set_coords(vc, 24, 24)

    # 1. Создание братчины.
    out = await send(va, "братчина создать Медведь и Ладья")
    assert "Медведь и Ладья" in out and "глава" in out, out
    print("1. создание братчины и экран главы: OK")

    # 2. Приглашение участника. Экран главы показывает сводку без списка
    #    участников — счётчик обновляется при следующем открытии.
    await send(va, f"братчина пригласить {vb}")
    await send(vb, "братчина принять приглашение")
    out = await send(va, "братчина")
    assert "Участников: 2" in out, out
    assert "Участники:" not in out, "список участников уехал на свой экран:" + out
    member = await db.get_member_clan(vb)
    assert member is not None and member["id"] == (await db.get_member_clan(va))["id"]
    print("2. приглашение участника: OK")

    # 3. Казна: остаток, экран взноса с короткими кнопками, взнос кнопкой.
    msg_t = Msg(va, "братчина казна")
    await game_main.route_message(msg_t)
    out = " ".join(msg_t.answers)
    assert "Казна" in out, out
    kbl = _kb_labels(msg_t.keyboards)
    assert "📦 Взнос" in kbl and "📜 История" in kbl, kbl
    assert not any(lb.lstrip("💰").strip() == "Казна" for lb in kbl if lb), \
        "кнопка «Казна» на экране казны — само-ссылка: " + repr(kbl)
    await db.save_resources(vb, {"wood": 500, "gold": 500, "grain": 500,
                                 "stone": 500, "iron": 500})
    out = await send(vb, "братчина взнос")
    assert "Взнос" in out, out
    out = await send(vb, "📦 Дерево 100")
    clan = await db.get_clan((await db.get_member_clan(vb))["id"])
    assert clan["wood"] >= 100, clan["wood"]
    # Взнос не рассылается всей братчине: глава не должен получать спам.
    notes = await db.get_notifications(va)
    assert not any("внёс" in r["text"] for r in notes), [r["text"] for r in notes]
    print("3. казна, экран взноса кнопками и без флуда: OK")

    # 4. Назначение старшины и понижение. Роли видны на экране «👥 Участники»,
    #    а не в главной сводке (оттуда список убран).
    await send(va, f"братчина назначить {vb} старшина")
    role = await db.get_clan_role(vb)
    assert role == "officer", role
    out = await send(va, "братчина участники")
    assert "старшина" in out, out
    await send(va, f"братчина назначить {vb} дружинник")
    assert await db.get_clan_role(vb) == "member", await db.get_clan_role(vb)
    print("4. назначение/понижение роли: OK")

    # 4б. «🛡 Управление»: у главы — порядок, у дружинника — только выход.
    #     На главном экране — только разделы, и кнопки роспуска нет нигде.
    msg_m = Msg(va, "братчина управление")
    await game_main.route_message(msg_m)
    kbl = _kb_labels(msg_m.keyboards)
    for label in ("✉️ Пригласить", "📥 Заявки", "🛡 Назначить", "🚫 Исключить",
                  "✏️ Переименовать братчину"):
        assert label in kbl, (label, kbl)
    assert "🚪 Выйти" not in kbl, kbl
    msg_main = Msg(va, "братчина")
    await game_main.route_message(msg_main)
    kbl_main = _kb_labels(msg_main.keyboards)
    assert "🛡 Управление" in kbl_main, kbl_main
    for gone in ("🚪 Выйти", "💥 Распустить", "✉️ Пригласить", "🚫 Исключить"):
        assert gone not in kbl_main, (gone, kbl_main)
    msg_m2 = Msg(vb, "братчина управление")
    await game_main.route_message(msg_m2)
    kbl_member = _kb_labels(msg_m2.keyboards)
    assert "🚪 Выйти" in kbl_member, kbl_member
    for label in ("✉️ Пригласить", "📥 Заявки", "🛡 Назначить", "🚫 Исключить",
                  "✏️ Переименовать братчину"):
        assert label not in kbl_member, (label, kbl_member)
    print("4б. «Управление»: кнопки по роли, роспуск убран отовсюду: OK")

    # 4в. Права следуют за кнопками: дружинник тех же действий не сделает.
    out = await send(vb, f"братчина пригласить {vc}")
    assert "глава или старшина" in out, out
    out = await send(vb, f"братчина назначить {vb} старшина")
    assert "глава или старшина" in out, out
    out = await send(vb, f"братчина исключить {va}")
    assert "глава или старшина" in out, out
    assert await db.get_member_clan(vc) is None, "дружинник позвал игрока"
    assert await db.get_clan_role(vb) == "member", await db.get_clan_role(vb)
    print("4в. дружинник командой не приглашает, не назначает и не исключает: OK")

    # 5. Исключение.
    out = await send(va, f"братчина исключить {vb}")
    assert await db.get_member_clan(vb) is None, "не исключён"
    print("5. исключение участника: OK")

    # 6. Выход главы запрещён, роспуск — с подтверждением.
    out = await send(va, "братчина выйти")
    assert "распусти" in out, out
    out = await send(va, "братчина распустить подтвердить")
    assert "не в братчине" in out, out
    assert await db.get_member_clan(va) is None, "не распущено"
    print("6. запрет выхода главе и роспуск с подтверждением: OK")

    # 7. «Назад» из экрана братчины ведёт на главный экран (кнопка братчины
    #    живёт на главной клавиатуре с 21.09), а не зацикливается.
    out = await send(va, "братчина")
    assert "не в братчине" in out, out
    out = await send(va, "Назад")
    assert "не в братчине" not in out, "«Назад» зациклил братчину: " + out
    assert "Сила атаки" in out, "«Назад» не вернул на главный экран: " + out
    print("7. «Назад» из братчины ведёт на главный экран: OK")

    # 8. «Назад» из подменю братчины ведёт к меню братчины.
    await db.create_clan(vb, "Вторая")
    out = await send(vb, "братчина казна")
    assert "Казна" in out, out
    out = await send(vb, "Назад")
    assert "Братчина" in out and "Казна" not in out.split("\n")[0], "«Назад» из казны: " + out
    print("8. «Назад» из казны ведёт к меню братчины: OK")

    await reset([va, vb])
    print("\nТЕСТЫ БРАТЧИНЫ ПРОЙДЕНЫ")


asyncio.run(main())

