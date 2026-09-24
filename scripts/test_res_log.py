"""Журнал движений ресурсов: след каждого движения, экран и возврат по записи.

Что стережём. Журнал — свидетель, а не распорядитель: сбой записи не должен
отменять игроку находку, но сама запись обязана честно показать, что пришло и
что ушло. На этом стоит и разбор пропажи, и возврат владельцем.

Проверяем:
1. отметка о возврате доезжает миграцией на базу, где журнала ещё не было;
2. движения пишутся с видом, знаком и причиной (найм, доход города);
3. в журнал идёт то, что ЛЕГЛО в амбары, а не то, что обещали;
4. десятина в казну братчины — своя пропажа, а не дыра в добыче;
5. экран листается, чужой журнал открыт только владельцу;
6. возврат проходит один раз, разворачивает знак и уважает потолок амбаров;
7. уборщик берёт только старое.
"""
import asyncio
import json
import os
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import aiosqlite

import config
import db
import main as game_main
from game.buildings import city_storage_cap
from game.janitor import res_log_cutoff

OWNER = 999901
OTHER = 999902


class Msg:
    def __init__(self, vk_id, text=""):
        self.from_id = str(vk_id)
        self.text = text
        self.peer_id = int(vk_id)
        self.answers = []
        self.keyboards = []

    async def answer(self, text, **kwargs):
        self.answers.append(text)
        self.keyboards.append(kwargs.get("keyboard"))


async def send(vk, text):
    m = Msg(vk, text)
    await game_main.route_message(m)
    return " ".join(m.answers)


async def send_full(vk, text):
    m = Msg(vk, text)
    await game_main.route_message(m)
    return m


def labels(m):
    """Подписи кнопок из клавиатур ответа (ВК отдаёт их юникод-эскейпом)."""
    out = []
    for raw in m.keyboards:
        if not raw:
            continue
        data = json.loads(raw) if isinstance(raw, str) else raw
        for row in data.get("buttons", []):
            for btn in row:
                out.append(btn.get("action", {}).get("label", ""))
    return out


async def reset(vk):
    async with aiosqlite.connect(db.DB_PATH) as d:
        for t in ("players", "buildings", "armies", "sciences", "trainings",
                  "res_log", "clan_members"):
            await d.execute(f"DELETE FROM {t} WHERE vk_id=?", (vk,))
        await d.commit()


async def rows(vk, limit=40):
    return await db.get_res_log(vk, limit=limit)


async def legacy_res_log(path):
    """База, где журнал завёлся без отметки о возврате (как было до правки)."""
    async with aiosqlite.connect(path) as d:
        await d.execute(
            "CREATE TABLE res_log (id INTEGER PRIMARY KEY AUTOINCREMENT,"
            " vk_id INTEGER NOT NULL, ts INTEGER NOT NULL, kind TEXT NOT NULL,"
            " resource TEXT NOT NULL, amount INTEGER NOT NULL, note TEXT)")
        await d.commit()


async def main() -> None:
    # 1. Миграция: база со старым журналом получает колонку отметки.
    legacy = os.path.join(tempfile.mkdtemp(), "legacy.db")
    db.DB_PATH = legacy
    await legacy_res_log(legacy)
    await db.init_db()
    async with aiosqlite.connect(legacy) as d:
        cur = await d.execute("PRAGMA table_info(res_log)")
        cols = {row[1] for row in await cur.fetchall()}
    assert "refunded" in cols, cols
    print("1. старая база: миграция добавила отметку о возврате: OK")

    # Стенд: живая база, двое игроков, владелец — один из них.
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_res_log.db")
    await db.init_db()
    config.OWNER_IDS = {OWNER}
    for vk, name in ((OWNER, "Владелец"), (OTHER, "Друг")):
        await reset(vk)
        await db.create_player(vk, name, "polyane")
        await db.set_coords(vk, 50, 50)
        # Клети 10 ур.: потолок амбаров не мешает смотреть на движения;
        # Дружинный двор — чтобы пехоту можно было нанять живой командой.
        async with aiosqlite.connect(db.DB_PATH) as d:
            await d.execute("UPDATE buildings SET level=10 WHERE vk_id=? AND code='kleti'", (vk,))
            await d.execute(
                "UPDATE buildings SET level=1, ready_at=NULL, target_level=NULL"
                " WHERE vk_id=? AND code='dvor_druzhiny'", (vk,))
            await d.commit()

    # 2. Настоящий путь траты: найм войска.
    await send(OWNER, "нанять пехота 5")
    spent = [r for r in await rows(OWNER) if r["kind"] == "hire"]
    assert spent, "найм не попал в журнал"
    assert all(int(r["amount"]) < 0 for r in spent), spent
    assert "найм" in (spent[0]["note"] or "").lower(), spent[0]
    print("2. найм войска: строки вида «найм» со знаком минус: OK")

    # 3. Доход города пишется одним движением (тик-строка с причиной).
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("UPDATE players SET last_tick=? WHERE vk_id=?",
                        (int(time.time()) - 3600, OWNER))
        await d.commit()
    await send(OWNER, "главная")
    tick_rows = [r for r in await rows(OWNER) if r["kind"] == "tick"]
    assert tick_rows, "доход города не попал в журнал"
    print("3. часовой тик города: движение в журнале: OK")

    # 4. В журнале — то, что легло в амбары, а не обещанное.
    levels = await db.get_levels(OWNER)
    cap = city_storage_cap(levels, await db.get_sciences(OWNER))
    await db.save_resources(OWNER, {"wood": cap - 100})
    left = await db.apply_loot(OWNER, {"wood": 500}, kind="find", note="проба находки")
    assert left == {"wood": 400}, left
    landed = [r for r in await rows(OWNER) if r["kind"] == "find"][0]
    assert int(landed["amount"]) == 100, landed
    print("4. переполнение: в журнал ушло 100 из 500 (легла только сотня): OK")

    # 5. Десятина братчины — своя строка, добыча — своя.
    clan_id = await db.create_clan(OWNER, "Дружина")
    await db.join_clan(OTHER, clan_id)
    await db.apply_robbery_loot(OTHER, {"gold": 1000}, kind="loot", note="грабёж пробы")
    got = await rows(OTHER)
    tithe = [r for r in got if r["kind"] == "tithe"]
    loot = [r for r in got if r["kind"] == "loot"]
    assert tithe and int(tithe[0]["amount"]) == -100, tithe
    assert loot and int(loot[0]["amount"]) == 900, loot
    print("5. десятина: 100 в казну братчины и 900 в добыче: OK")

    # 6. Экран: своё добро и листание по кнопке со страницей в подписи.
    for i in range(10):
        await db.apply_loot(OWNER, {"stone": 10 + i}, kind="find", note="проба #{}".format(i))
    m = await send_full(OWNER, "журнал")
    text = " ".join(m.answers)
    assert "📒 Журнал" in text and "Страница 1 из" in text, text
    assert "#" in text and "проба" in text, text
    assert any("Журнал 2/" in lab for lab in labels(m)), labels(m)
    page2 = await send(OWNER, "Журнал 2/2 ▶")
    assert "Страница 2 из" in page2, page2
    print("6. экран журнала: строки и листание по кнопке: OK")

    # 7. Чужой журнал — только владельцу игры.
    mine = await send(OTHER, "журнал Друг")
    assert "владельцу игры" in mine, mine
    seen = await send(OWNER, "журнал Друг")
    assert "📒 Журнал" in seen and "Друг" in seen, seen
    print("7. чужой журнал: владельцу открыт, игроку нет: OK")

    # 8. Возврат по трате: ресурс этой записи возвращается, запись помечается.
    hire = [r for r in await rows(OWNER) if r["kind"] == "hire"][0]
    res_name = hire["resource"]
    before = dict(await db.get_player(OWNER))
    res = await db.refund_res_log(int(hire["id"]))
    assert res["ok"] and not res["left"], res
    after = dict(await db.get_player(OWNER))
    assert after[res_name] == before[res_name] - int(hire["amount"]), \
        (res_name, before[res_name], after[res_name])
    mark = [r for r in await rows(OWNER) if int(r["id"]) == int(hire["id"])][0]
    assert int(mark["refunded"]) == 1, mark
    assert [r for r in await rows(OWNER) if r["kind"] == "refund"], "возврат не записан"
    print("8. возврат по трате: добро вернулось, запись помечена: OK")

    # 9. Дважды по одной записи вернуть нельзя — ни командой, ни кнопкой.
    twice = await send(OWNER, "журнал вернуть {}".format(hire["id"]))
    assert "Не вышло" in twice, twice
    print("9. повторный возврат по той же записи отклонён: OK")

    # 10. Возврат находки забирает её назад; чужак вернуть не может.
    await db.apply_loot(OWNER, {"stone": 300}, kind="find", note="проба возврата")
    find = [r for r in await rows(OWNER) if r["kind"] == "find"
            and int(r["amount"]) == 300][0]
    before = dict(await db.get_player(OWNER))
    await db.refund_res_log(int(find["id"]))
    after = dict(await db.get_player(OWNER))
    assert after["stone"] == before["stone"] - 300, (before["stone"], after["stone"])
    alien = await send(OTHER, "журнал вернуть {}".format(find["id"]))
    assert "владельца игры" in alien, alien
    print("10. находка забрана назад; игрок возврат не делает: OK")

    # 11. Возврат уважает потолок амбаров: что не влезло — сказано прямо.
    await db.save_resources(OWNER, {"iron": cap})
    loss = await db.apply_loot(OWNER, {"iron": 100}, kind="raid", note="проба урона")
    assert loss == {"iron": 100}, loss
    await db.log_res(OWNER, "raid", {"iron": -50}, "проба урона")
    hurt = [r for r in await rows(OWNER) if r["kind"] == "raid"][0]
    res = await db.refund_res_log(int(hurt["id"]))
    assert res["ok"] and res["left"] == {"iron": 50}, res
    p = dict(await db.get_player(OWNER))
    assert p["iron"] == cap, p["iron"]
    print("11. полные амбары: вернулось 50 из 100, остальное в остатке: OK")

    # 12. Сбой журнала не отменяет игроку трату: он свидетель, а не распорядитель.
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("ALTER TABLE res_log RENAME TO res_log_bak")
        await d.commit()
    try:
        assert await db.spend_resources(OWNER, {"gold": 10}, kind="spend", note="проба сбоя")
    finally:
        async with aiosqlite.connect(db.DB_PATH) as d:
            await d.execute("ALTER TABLE res_log_bak RENAME TO res_log")
            await d.commit()
    print("12. журнал недоступен: трата всё равно прошла: OK")

    # 13. Уборщик берёт только старое.
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute(
            "INSERT INTO res_log (vk_id, ts, kind, resource, amount, note)"
            " VALUES (?, ?, 'find', 'gold', 5, 'древняя запись')",
            (OWNER, int(time.time()) - 40 * 86400))
        await d.commit()
    old = await db.count_res_log_older(res_log_cutoff())
    assert old == 1, old
    gone = await db.prune_res_log(res_log_cutoff())
    assert gone == 1, gone
    left_rows = await rows(OWNER)
    assert all("древняя" not in (r["note"] or "") for r in left_rows)
    assert left_rows, "свежие записи должны остаться"
    print("13. уборка: ушла только месячная запись: OK")

    # 14. Кнопка возврата: у владельца она есть, у игрока нет.
    owner_labs = labels(await send_full(OWNER, "журнал"))
    other_labs = labels(await send_full(OTHER, "журнал"))
    assert any("Вернуть по записи" in lab for lab in owner_labs), owner_labs
    assert not any("Вернуть" in lab for lab in other_labs), other_labs
    print("14. кнопка возврата: владельцу есть, игроку нет: OK")

    # 15. Она спрашивает номер, а ответ без числа — не действие.
    asked = await send(OWNER, "↩ Вернуть по записи")
    assert "Номер записи" in asked, asked
    noisy = await send(OWNER, "потом")
    assert "номер" in noisy.lower(), noisy
    await db.apply_loot(OWNER, {"gold": 40}, kind="find", note="проба кнопки")
    mark = [r for r in await rows(OWNER) if (r["note"] or "") == "проба кнопки"][0]
    before = dict(await db.get_player(OWNER))
    done = await send(OWNER, str(mark["id"]))
    after = dict(await db.get_player(OWNER))
    assert after["gold"] == before["gold"] - 40, (before["gold"], after["gold"])
    assert "Возврат по записи" in done, done
    print("15. кнопка и ответ номером: находка забрана назад: OK")

    print("test_res_log: OK")


asyncio.run(main())
