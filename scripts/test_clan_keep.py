"""Замок братчины: основание, Скрижаль, исследования, стройки и бонусы.

Проверяем то, что легко сломать и трудно заметить в игре: клетку под крепость
(вода, чужой город, владение, лагерь, особая клетка, край карты, даль от
города главы), права (ставит только глава, дела ведут глава и старшина),
вклад очков с потолком Скрижали, две ступени работы (исследование за очки
Скрижали, стройка за ресурсы казны), а также два живых бонуса — наука
участникам и дальность дозора.
"""
import asyncio
import json
import os
import re
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import aiosqlite

import db
import main as game_main
from game import march, tick, worldmap
from game.buildings import city_storage_cap
from game.keep import (CLAN_STORE_BASE, CLAN_STORE_PER_LEVEL, KEEP_TECHS,
                       MAX_DIST_FROM_LEADER, TECH_BY_CODE, clan_store_cap,
                       keep_facts, level_cost, level_of, science_bonus)
from game.wall import wall_hp as city_wall_hp

# Знак крепости — тот же, что рисует карта и зовут её кнопки.
KEEP_MARK = worldmap.KEEP_MARK


class Msg:
    def __init__(self, vk_id, text):
        self.from_id = str(vk_id)
        self.text = text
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


async def reset(vks):
    async with aiosqlite.connect(db.DB_PATH) as d:
        for t in ("players", "buildings", "armies", "sciences", "clan_members",
                  "notifications", "buffs", "clan_keeps", "clan_keep_techs",
                  "clan_keep_built", "clan_keep_contrib", "estates", "camps",
                  "clan_treasury_log", "clan_pending"):
            if t in ("clan_keeps", "clan_keep_techs", "clan_keep_built",
                     "clan_keep_contrib", "estates", "camps"):
                await d.execute(f"DELETE FROM {t}")
                continue
            for vk in vks:
                await d.execute(f"DELETE FROM {t} WHERE vk_id=?", (vk,))
        await d.execute("DELETE FROM clans")
        await d.execute("DELETE FROM clan_diplomacy")
        await d.execute("DELETE FROM clan_treasury_log")
        await d.commit()


async def set_treasury(clan_id, **res):
    """Казна братчины: стройка берёт добро именно отсюда."""
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute(
            "UPDATE clans SET gold=?, wood=?, grain=?, stone=?, iron=? WHERE id=?",
            (res.get("gold", 0), res.get("wood", 0), res.get("grain", 0),
             res.get("stone", 0), res.get("iron", 0), clan_id))
        await d.commit()


async def treasury(clan_id):
    async with aiosqlite.connect(db.DB_PATH) as d:
        cur = await d.execute("SELECT * FROM clans WHERE id=?", (clan_id,))
        cur.row_factory = aiosqlite.Row
        return dict(await cur.fetchone())


async def make_due(field):
    """Сдвигает срок дела в прошлое, чтобы оно закрылось без ожидания."""
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("UPDATE clan_keeps SET {}=?".format(field),
                        (int(time.time()) - 1,))
        await d.commit()


async def deliver_caravans(vk_from):
    """Подгоняет караваны игрока и отдаёт их доставке — как это делает задачник."""
    from game.sweepers import _deliver_transfer
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("UPDATE transfers SET ready_at = 0 WHERE vk_from = ?", (vk_from,))
        await d.commit()
    for item in await db.finish_transfers_due(int(time.time())):
        await _deliver_transfer(item)


async def arrive_march(march_id):
    """Доводит поход до точки: строку забирает задачник и разрешает её."""
    from game.sweepers import _process_march
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("UPDATE marches SET ready_at = 0 WHERE id = ?", (march_id,))
        await d.commit()
    for march in await db.finish_marches_due(int(time.time())):
        await _process_march(march)


async def last_march(vk_id, kind=None):
    """Самый свежий поход игрока: за время проверки их бывает несколько."""
    found = None
    for march in await db.get_marches(vk_id):
        if kind and march.get("kind") != kind:
            continue
        if found is None or int(march["id"]) > int(found["id"]):
            found = march
    return found


def free_cell(x0, y0, x1=None, y1=None):
    """Сухая клетка рядом: на воде и на особых клетках крепость не встанет."""
    x1 = x1 or x0 + 30
    y1 = y1 or y0 + 30
    for x in range(x0, x1):
        for y in range(y0, y1):
            if worldmap.is_special_cell(x, y):
                continue
            if worldmap.terrain_base(worldmap.terrain_at(x, y)) != "💧":
                return x, y
    raise AssertionError("не нашлось сухой клетки")


def water_cell():
    for x in range(1, worldmap.SIZE - 1):
        for y in range(1, worldmap.SIZE - 1):
            if worldmap.terrain_base(worldmap.terrain_at(x, y)) == "💧":
                return x, y
    raise AssertionError("не нашлось воды")


async def main():
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_clan_keep.db")
    await db.init_db()
    va, vb, vc, vd, ve = 990101, 990102, 990103, 990104, 990105
    await reset([va, vb, vc, vd, ve])
    # Глава живёт в (40,40): крепость ставится не дальше 50 клеток от его города.
    # ve — гость без братчины: он и ходит к чужой крепости.
    for vk, name, x, y in ((va, "Глава", 40, 40), (vb, "Старшина", 44, 40),
                           (vc, "Дружинник", 48, 40), (vd, "Чужой", 120, 120),
                           (ve, "Гость", 50, 48)):
        await db.create_player(vk, name, "polyane")
        await db.set_coords(vk, x, y)
    await send(va, "братчина создать Дружина")
    await send(va, f"братчина пригласить {vb}")
    await send(vb, "братчина принять приглашение")
    await send(va, f"братчина пригласить {vc}")
    await send(vc, "братчина принять приглашение")
    await send(va, f"братчина назначить {vb} старшина")
    clan = await db.get_member_clan(va)
    assert clan is not None

    # 1. Клетка: вода, чужой город, владение, лагерь и особая клетка — отказ.
    wx, wy = water_cell()
    out = await send(va, f"крепость основать Китеж {wx} {wy}")
    assert "вода" in out, out
    print("1. вода под крепостью отклонена: OK")

    spot = free_cell(45, 45)
    out = await send(va, f"крепость основать Китеж {spot[0]} {spot[1]}")
    # Чужого города тут ещё нет — ставим крепость и снимаем её для чистоты.
    assert "встала" in out, out
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("DELETE FROM clan_keeps")
        await d.commit()

    city_spot = (41, 45)
    assert worldmap.terrain_base(worldmap.terrain_at(*city_spot)) != "💧"
    other = await db.get_player(vd)
    await db.set_coords(vd, city_spot[0], city_spot[1])
    out = await send(va, f"крепость основать Китеж {city_spot[0]} {city_spot[1]}")
    assert "Здесь город" in out, out
    print("2. чужая клетка города отклонена: OK")

    estate_spot = free_cell(50, 50)
    await db.add_estate(vc, "solyanaya_varnitsa", 1, *estate_spot)
    out = await send(va, f"крепость основать Китеж {estate_spot[0]} {estate_spot[1]}")
    assert "владением" in out, out
    print("3. владение в клетке отклонено: OK")

    camp_spot = free_cell(53, 53)
    await db.spawn_camp(camp_spot[0], camp_spot[1], 100)
    out = await send(va, f"крепость основать Китеж {camp_spot[0]} {camp_spot[1]}")
    assert "лагерем" in out, out
    print("4. лагерь ватаги в клетке отклонён: OK")

    out = await send(va, "крепость основать Китеж 100 100")
    assert "особая клетка" in out, out
    out = await send(va, "крепость основать Китеж 500 500")
    assert "За краем карты" in out, out
    far = 40 + MAX_DIST_FROM_LEADER + 5
    out = await send(va, f"крепость основать Китеж {far} 40")
    assert "Далеко" in out, out
    print("5. Архикурган, край карты и даль от города главы: отказ: OK")

    # 2. Ставит только глава, крепость одна на братчину.
    found_spot = free_cell(46, 46)
    out = await send(vb, f"крепость основать Чужая {found_spot[0]} {found_spot[1]}")
    assert "ещё не поставила крепость" in out, out
    out = await send(va, "{} Основать Заставу".format(KEEP_MARK))
    assert "клетку" in out, out  # кнопка спрашивает имя и клетку
    out = await send(va, f"крепость основать Преславль {found_spot[0]} {found_spot[1]}")
    assert "Преславль" in out and "встала" in out, out
    keep = await db.get_keep(clan["id"])
    assert keep is not None and keep["level"] == 1, dict(keep or {})
    assert int(keep["x"]) == found_spot[0] and int(keep["y"]) == found_spot[1]
    out = await send(va, f"крепость основать Вторая {found_spot[0] + 1} {found_spot[1]}")
    assert "уже есть" in out, out
    print("6. Заставу ставит глава, и она одна: OK")

    # Вторая крепость у другой братчины — не ближе MIN_KEEP_DIST.
    await send(vd, "братчина создать Одиночки")
    twin = await db.get_member_clan(vd)
    out = await send(vd, f"крепость основать Рядом {found_spot[0]} {found_spot[1] + 1}")
    assert "Слишком близко" in out or "занята" in out, out
    print("7. чужая крепость не встаёт вплотную: OK")

    # 3. Кнопка в братчине носит имя ступени, а в тексте видна крепость.
    m = await send_full(va, "братчина")
    joined = " ".join(m.answers)
    assert "Крепость «Преславль» — Застава" in joined, joined
    board = labels(m)
    assert any("На Заставу" in l for l in board), board
    print("8. кнопка и строка крепости на экране братчины: OK")

    # 4. Скрижаль: вклад уходит у игрока, ложится в общий счёт и виден по именам.
    # Очки у игрока ещё и капают по тику — свои 500 проверяем по просадке.
    await db.add_science_points(vc, 1000)
    vc_before = float((await db.get_player(vc))["science_points"])
    out = await send(vc, "крепость внести 500")
    assert "500" in out, out
    vc_player = await db.get_player(vc)
    assert 400 <= vc_before - float(vc_player["science_points"]) <= 560, (
        vc_before, vc_player["science_points"])
    keep = await db.get_keep(clan["id"])
    assert int(keep["science_points"]) == 500, dict(keep)
    contrib = await db.get_keep_contrib(clan["id"])
    assert contrib and contrib[0]["vk_id"] == vc and int(contrib[0]["amount"]) == 500, contrib
    m = await send_full(vc, "📜 Скрижаль")
    assert "Дружинник — 500" in " ".join(m.answers), m.answers
    print("9. вклад в Скрижаль виден по именам: OK")

    # Что братчина может открыть сейчас: на Заставе — только следующая ступень
    # и Стена, а дальние ступени и здания ждут своего шага и в списке не висят
    # (23.09). Дома летописца тут нет: очки в Скрижаль несут только участники,
    # за добро их не купить.
    vault = "\n".join(m.answers)
    assert "Острог" in vault and "Кремль" not in vault, vault
    assert "Стена" in vault and "Дом летописца" not in vault, vault
    assert "золота" not in vault, vault
    for hidden in ("Книжная палата", "Тракт", "Сторожевая черта"):
        assert hidden not in vault, (hidden, vault)
    # Сколько копить: братчина собирает в час — тем же счётом, что тик (двор,
    # капище, науки, знамёна каждого участника и Книжная палата сверху).
    from game.banners import banner_effects
    from game.tick import science_per_hour
    from screens.keep import clan_science_rate

    expected = 0.0
    for member in await db.clan_members_info(clan["id"]):
        vk_m = member["vk_id"]
        expected += (science_per_hour(await db.get_levels(vk_m),
                                      await db.get_sciences(vk_m))
                     * banner_effects(await db.get_banners(vk_m))["science"])
    got = await clan_science_rate(clan["id"], await db.get_keep_built(clan["id"]))
    assert abs(got - expected) < 0.01, (got, expected)
    shown = re.search(r"собирает ([\d.]+) очков в час", vault)
    assert shown and abs(float(shown.group(1)) - round(got, 1)) < 0.11, vault
    # В Скрижали было 500 очков: до Стены не хватает 3000, и это видно числом.
    # Срока копилки не пишем: сколько за это время успеет собраться — догадка,
    # а не факт (23.09).
    points = int((await db.get_keep(clan["id"]))["science_points"])
    assert points == 500, points
    assert "Не хватает 3000" in vault, vault
    assert re.search(r"Не хватает 3000\s*(?:\n|$)", vault), vault
    assert "копить" not in vault, vault
    print("9а. Скрижаль: что можно открыть и сколько очков не хватает: OK")

    # 5. Потолок Скрижали: влезает только остаток, лишнее возвращается.
    await db.add_science_points(vc, 20000)
    before = float((await db.get_player(vc))["science_points"])
    m = await send(vc, "крепость внести 20000")
    keep = await db.get_keep(clan["id"])
    assert int(keep["science_points"]) == 8000, dict(keep)  # потолок Заставы
    after = float((await db.get_player(vc))["science_points"])
    assert 7000 <= before - after <= 7600, (before, after)
    assert "не влезло" in m, m
    m = await send(vc, "крепость внести 100")
    assert "полна" in m, m
    # Вклад начинается с сотни: десять очков в Скрижаль не несут.
    m = await send(vc, "крепость внести 10")
    assert "с сотни" in m, m
    print("10. потолок Скрижали держит счёт, лишнее не пропадает: OK")

    # 11а. Скрижаль набирают только участники: ни обмена, ни покупки очков за
    # добро в крепости нет (23.09). Старая команда переписки молчит, казна цела,
    # а Заставе больше не нужна ячейка — держать на ней нечего.
    assert "dom_letopistsa" not in TECH_BY_CODE, list(TECH_BY_CODE)
    assert level_of(1).cells == 0, "у Заставы нечего держать — ячейка не нужна"
    await set_treasury(clan["id"], gold=20000)
    points_before = int((await db.get_keep(clan["id"]))["science_points"])
    out = await send(vb, "крепость переписать 1000")
    assert KEEP_MARK in out and "Летописец" not in out, out  # просто карточка крепости
    assert (await treasury(clan["id"]))["gold"] == 20000, await treasury(clan["id"])
    keep = await db.get_keep(clan["id"])
    assert int(keep["science_points"]) == points_before, dict(keep)
    ops = await db.get_treasury_ops(clan["id"], 10)
    assert not any(op["kind"] == "rewrite" for op in ops), ops
    await set_treasury(clan["id"])
    print("11а. Скрижаль набирают только участники: за добро очков не дают: OK")

    # 6. Исследование в Скрижали: глава и старшина, за очки, без ресурсов.
    out = await send(vc, "крепость изучить Острог")
    assert "ведёт чин" in out, out
    out = await send(vb, "крепость изучить Книжная палата")
    assert "Нужна ступень" in out, out
    out = await send(vb, "крепость изучить Острог")
    assert "Начато исследование" in out, out
    # Весть — только факт: ни второго счёта, ни приписки про стройку за казну.
    assert "\n" not in out and "стройк" not in out.lower(), out
    keep = await db.get_keep(clan["id"])
    assert keep["tech_code"] == "keep2", dict(keep)
    assert int(keep["science_points"]) == 2000, dict(keep)  # 8000 − 6000
    # До конца исследования ставить нечего: изученного дела ещё нет.
    out = await send(vb, "крепость поставить Острог")
    assert "не изучено" in out, out
    # Отказ говорит факт, а не дорогу к Скрижали: она рядом кнопкой.
    assert "Скрижал" not in out, out
    out = await send(vb, "крепость изучить Острог")
    assert "уже идёт" in out, out
    print("11. исследование ведут глава и старшина, цена списана: OK")

    # 7. Стройка: сперва казну проверяют, потом берут ресурсы и время.
    await make_due("tech_ready_at")
    await send(va, "крепость")
    keep = await db.get_keep(clan["id"])
    techs = await db.get_keep_techs(clan["id"])
    assert "keep2" in techs and int(keep["level"]) == 1, dict(keep)
    await set_treasury(clan["id"])  # казна пуста — стройку не начать
    out = await send(vb, "крепость поставить Острог")
    assert "Казна не потянет" in out and "дерево" in out, out
    await set_treasury(clan["id"], wood=2000, stone=1000, iron=500)
    out = await send(vb, "{} поставить Острог, 2 ур".format(KEEP_MARK))
    assert "Начата стройка" in out, out
    chest = await treasury(clan["id"])
    assert (chest["wood"], chest["stone"], chest["iron"]) == (500, 100, 100), chest
    keep = await db.get_keep(clan["id"])
    assert keep["build_code"] == "keep2", dict(keep)
    out = await send(vb, "крепость поставить Острог")
    assert "Стройка уже идёт" in out, out
    print("12. стройка берёт ресурсы казны и ждёт своего срока: OK")

    # 8. Завершение: ступень поднялась, кнопка сменилась, весть ушла братчине.
    await make_due("build_ready_at")
    m = await send_full(va, "крепость")
    joined = " ".join(m.answers)
    assert "Острог" in joined, joined
    m = await send_full(va, "братчина")
    assert any("В Острог" in l for l in labels(m)), labels(m)
    keep = await db.get_keep(clan["id"])
    assert int(keep["level"]) == 2 and not keep["build_code"], dict(keep)
    news = await db.get_notifications(vc)
    assert any("Крепость поднялась" in (n.get("text") or "") for n in news), news
    print("13. ступень поднялась, кнопка сменилась, весть дошла: OK")

    # Ступень выше — открылись её здания: у Острога ячеек две, и ни одна не
    # занята (изучен только сам Острог — он ячейки не берёт), поэтому видны оба
    # его здания. Сторожевая черта ждёт третьего шага.
    techs_now = await db.get_keep_techs(clan["id"])
    assert "keep2" in techs_now, techs_now
    assert not [t for t in KEEP_TECHS if t.cell and t.code in techs_now], techs_now
    vault = "\n".join((await send_full(va, "📜 Скрижаль")).answers)
    assert "Рубленый город" in vault and "Кремль" not in vault, vault
    assert "Книжная палата" in vault and "Тракт" in vault, vault
    assert "Сторожевая черта" not in vault, vault
    # Ячейка ступени держит: у Заставы их ноль — зданий, что её занимают, ей
    # не предлагают вовсе (одно правило и для строк, и для кнопок).
    from screens.keep import open_research

    starter = {t.code for t in open_research({"level": 1}, set())}
    assert "stena" in starter and "knizhnaya_palata" not in starter, starter
    print("13а. Острог открыл свои здания, и ячейки считаются: OK")

    # 8. Ступень сама по себе науки участникам больше не даёт: этот баф ушёл
    # на здание (Книжную палату), и до её стройки в тике ничего не меняется.
    bonuses = await db.keep_bonuses(va)
    assert bonuses["science"] == 0.0 and bonuses["recon"] == 1.0, bonuses
    assert bonuses["march"] == 0.0, bonuses
    now = int(time.time())
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("UPDATE players SET last_tick = ?, science_points = 0", (now - 3600,))
        await d.commit()
    await tick.collect(dict(await db.get_player(va)))
    await tick.collect(dict(await db.get_player(vd)))
    gain_member = float((await db.get_player(va))["science_points"])
    gain_outsider = float((await db.get_player(vd))["science_points"])
    assert gain_outsider > 0, gain_outsider
    assert abs(gain_member / gain_outsider - 1.0) < 0.005, (gain_member, gain_outsider)
    print("14. ступень крепости науки участникам не даёт: OK")

    # 9. Книжная палата: изучения мало — наука идёт только от отстроенного,
    # и растёт она уровнями, у каждого своя цена и свой срок.
    await db.add_science_points(vb, 6000)
    await send(vb, "крепость внести 6000")
    out = await send(vb, "крепость изучить Книжная палата")
    assert "Начато исследование" in out, out
    await make_due("tech_ready_at")
    await send(va, "крепость")
    techs = await db.get_keep_techs(clan["id"])
    assert "knizhnaya_palata" in techs, techs
    assert (await db.keep_bonuses(va))["science"] == 0.0
    await set_treasury(clan["id"], wood=1500, stone=800, gold=100, iron=0)
    out = await send(vb, "крепость поставить Книжная палата")
    assert "не хватает" in out and "золото" in out, out
    await set_treasury(clan["id"], wood=1500, stone=800, gold=400, iron=0)
    out = await send(vb, "крепость поставить Книжная палата")
    assert "Начата стройка" in out, out
    await make_due("build_ready_at")
    await send(va, "крепость")
    assert (await db.get_keep_built(clan["id"])).get("knizhnaya_palata") == 1
    one = science_bonus({"knizhnaya_palata": 1})
    assert abs((await db.keep_bonuses(va))["science"] - one) < 1e-9
    # Палата учит всю братчину: в счёте Скрижали та же прибавка, что в профиле
    # участника и в его тике.
    plain = await clan_science_rate(clan["id"], {})
    assert abs(await clan_science_rate(clan["id"], {"knizhnaya_palata": 1})
               - plain * (1 + one)) < 0.01, plain
    # Второй уровень: своя цена, свой срок, +10%.
    await set_treasury(clan["id"], wood=2700, stone=1440, gold=720, iron=0)
    out = await send(vb, "крепость поставить Книжная палата, 2 ур")
    assert "Начата стройка" in out, out
    await make_due("build_ready_at")
    await send(va, "крепость")
    assert (await db.get_keep_built(clan["id"])).get("knizhnaya_palata") == 2
    assert abs((await db.keep_bonuses(va))["science"]
               - science_bonus({"knizhnaya_palata": 2})) < 1e-9
    # Третий дотянет до потолка — дальше строить нечего.
    await set_treasury(clan["id"], wood=4860, stone=2592, gold=1296, iron=0)
    await send(vb, "крепость поставить Книжная палата")
    await make_due("build_ready_at")
    await send(va, "крепость")
    assert (await db.get_keep_built(clan["id"])).get("knizhnaya_palata") == 3
    out = await send(vb, "крепость поставить Книжная палата")
    assert "отстроено до конца" in out, out
    print("15. Книжная палата растёт уровнями и только после стройки: OK")

    # 10. Сторожевая черта: нужна третья ступень, дальше — по уровням.
    out = await send(vb, "крепость изучить Сторожевая черта")
    assert "Нужна ступень" in out, out
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("UPDATE clan_keeps SET level = 3, science_points = 9000"
                        " WHERE clan_id = ?", (clan["id"],))
        await d.commit()
    out = await send(vb, "крепость изучить Сторожевая черта")
    assert "Начато исследование" in out, out
    await make_due("tech_ready_at")
    await send(va, "крепость")
    await set_treasury(clan["id"], wood=1800, stone=1200, iron=500)
    out = await send(vb, "крепость поставить Сторожевая черта")
    assert "Начата стройка" in out, out
    await make_due("build_ready_at")
    await send(va, "крепость")
    assert (await db.get_keep_built(clan["id"])).get("storozhevaya_cherta") == 1
    assert (await db.keep_bonuses(va))["recon"] == 1.25
    await set_treasury(clan["id"], wood=3240, stone=2160, iron=900)
    assert "Начата стройка" in await send(vb, "крепость поставить Сторожевая черта")
    await make_due("build_ready_at")
    await send(va, "крепость")
    assert (await db.keep_bonuses(va))["recon"] == 1.5
    print("16. Сторожевая черта расширяет дозор по уровням: OK")

    # 11. Тракт: ускоряет походы братчины (и складывается со свитком).
    # Три здания берут три ячейки — для четвёртой нужна четвёртая ступень.
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("UPDATE clan_keeps SET level = 4 WHERE clan_id = ?", (clan["id"],))
        await d.commit()
    await db.add_science_points(va, 6000)
    await send(va, "крепость внести 6000")
    assert "Начато исследование" in await send(va, "крепость изучить Тракт")
    await make_due("tech_ready_at")
    await send(va, "крепость")
    await set_treasury(clan["id"], wood=2000, iron=600)
    assert "Начата стройка" in await send(va, "крепость поставить Тракт")
    await make_due("build_ready_at")
    await send(va, "крепость")
    assert abs((await db.keep_bonuses(va))["march"] - 0.03) < 1e-9
    assert abs(await march.speed_mult(va) - 0.97) < 1e-9, await march.speed_mult(va)
    assert abs(await march.speed_mult(vd) - 1.0) < 1e-9     # чужой братчине
    print("17. тракт братчины ускоряет походы участников: OK")

    # 9. «Назад» из крепости ведёт в братчину, из раздела крепости — в крепость.
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("UPDATE players SET menu = 'keep:vault' WHERE vk_id = ?", (va,))
        await d.commit()
    out = await send(va, "Назад")
    assert "Преславль" in out, out
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("UPDATE players SET menu = 'keep' WHERE vk_id = ?", (va,))
        await d.commit()
    out = await send(va, "Назад")
    assert "Братчина «Дружина»" in out, out
    print("20. «Назад» из крепости и её разделов: OK")

    # 12. Стена: десять уровней, у каждой ступени своя цена, а прочность и
    # перки — те же, что у городской стены (game.wall).
    await db.add_science_points(va, 4000)
    await send(va, "крепость внести 4000")
    assert "Начато исследование" in await send(va, "крепость изучить Стена")
    await make_due("tech_ready_at")
    await send(va, "крепость")
    keep_now = await db.get_keep(clan["id"])
    await db.set_coords(ve, int(keep_now["x"]) - 2, int(keep_now["y"]))
    spot = "крепость осмотреть {} {}".format(keep_now["x"], keep_now["y"])
    assert "🏗 Здания" in await send(ve, spot)          # стены нет — видно всё
    tech = TECH_BY_CODE["stena"]
    for level in range(1, 10):
        cost = level_cost(tech, level)
        await set_treasury(clan["id"], **{k: int(v) for k, v in cost.items()})
        out = await send(va, "{} поставить Стена, {} ур".format(KEEP_MARK, level))
        assert "Начата стройка" in out, (level, out)
        await make_due("build_ready_at")
        await send(va, "крепость")
        built = await db.get_keep_built(clan["id"])
        assert built.get("stena") == level, (level, built)
        if level == 3:
            # Отстроенное видно всем: прятать дела за стену было незачем.
            card = await send(ve, spot)
            assert "🏗 Здания" in card and "Стена" in card, card
    # Прочность крепостной стены — та же мера, что у городской (game.wall).
    facts_now = keep_facts(keep_now, await db.get_keep_built(clan["id"]))
    assert facts_now["hp"] == city_wall_hp(9), facts_now
    print("18. стена растёт уровнями до каменной: OK")

    # 13. Чужая крепость: гость видит ступень, стену словом и кладовую оценкой,
    # а не точные числа, видит её на карте и может принести дар караваном.
    card = await send(ve, spot)
    assert "Стена" in card and "на вид" in card, card
    assert "Кладовая" in card and "прочность" not in card.lower(), card
    assert "🏗 Здания" in card, card
    m = await send_full(ve, "карта")
    assert any(l.startswith(KEEP_MARK + " ") and "(" in l for l in labels(m)), labels(m)
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("UPDATE players SET menu = ? WHERE vk_id = ?",
                        ("keep:foreign:{}:{}".format(keep_now["x"], keep_now["y"]), ve))
        await d.commit()
    gift = await send(ve, "🎁 дар дерево 100")
    assert "📦 Караван к крепости «{}»".format(keep_now["name"]) in gift, gift
    assert "Дерево +100" in gift, gift
    print("19. чужая крепость читается без точных чисел и берёт дары: OK")

    # 14. Чужая крепость стоит на карте и открывается любому.
    keep_now = await db.get_keep(clan["id"])
    # Гость подходит к самой крепости: в кадре карты её и видно.
    await db.set_coords(ve, int(keep_now["x"]) - 2, int(keep_now["y"]))
    m = await send_full(ve, "карта")
    joined = " ".join(m.answers)
    assert KEEP_MARK in joined, joined   # знак крепости в поле карты
    board = labels(m)
    assert any(l.startswith(KEEP_MARK + " ") and "(" in l for l in board), board
    out = await send(ve, "{} {} ({};{})".format(KEEP_MARK, 
        keep_now["name"], keep_now["x"], keep_now["y"]))
    assert keep_now["name"] in out and "Дружина" in out, out
    assert "🏰" in out and "на вид" in out, out      # стена — живой оценкой
    assert "Кладовая" in out, out
    assert "от твоего города" in out, out
    # Гость без братчины видит просьбу о месте и дары — и ничего правит.
    m = await send_full(ve, "крепость осмотреть {} {}".format(keep_now["x"], keep_now["y"]))
    board = labels(m)
    assert any("Просить места" in l for l in board), board
    assert sum(1 for l in board if "дар" in l) == 4, board
    print("21. крепость видна на карте и открывается гостю: OK")

    # 13. Гость просит места — заявка уходит тому, чья это крепость.
    out = await send(ve, "✉️ Просить места")
    assert "Заявка" in out, out
    requests = await db.get_clan_pending(clan["id"], "apply")
    assert [r["vk_id"] for r in requests] == [ve], requests
    news = await db.get_notifications(va)
    assert any("просится в братчину" in (n.get("text") or "") for n in news), news
    print("22. заявка с чужой крепости дошла главе: OK")

    # 14. Дар: гость снаряжает караван, добро уходит сразу, а в казну
    # приедет — и тогда же ляжет в журнал.
    await deliver_caravans(ve)                     # хвосты прошлых проверок — не в счёт
    await set_treasury(clan["id"], gold=0, wood=0, stone=0, iron=0)
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("UPDATE players SET wood = 900 WHERE vk_id = ?", (ve,))
        await d.commit()
    # Обоз не в счёт этой проверки: нехватку добра считаем при живом обозе.
    await db.add_army(ve, "carrier", 12)
    await send(ve, "крепость осмотреть {} {}".format(keep_now["x"], keep_now["y"]))
    out = await send(ve, "🎁 дар дерево 500")
    assert "📦 Караван к крепости «{}»".format(keep_now["name"]) in out, out
    assert "Дерево +500" in out, out
    # Братчина знает о даре заранее — а не только по факту прибытия.
    news = await db.get_notifications(va)
    assert any("идёт караван" in (n.get("text") or "") for n in news), news
    # Добро списано сразу, в казне — пока ничего: оно в пути.
    assert int((await db.get_player(ve))["wood"]) == 400
    assert (await treasury(clan["id"]))["wood"] == 0
    await deliver_caravans(ve)
    assert (await treasury(clan["id"]))["wood"] == 500, await treasury(clan["id"])
    ops = await db.get_treasury_ops(clan["id"], 10)
    assert ops and ops[0]["kind"] == "gift" and int(ops[0]["amount"]) == 500, ops
    # Дар не сверх сил: без запаса — отказ, казна не растёт.
    out = await send(ve, "🎁 дар дерево 500")
    assert "Не хватает: дерево." in out, out
    assert (await treasury(clan["id"]))["wood"] == 500
    # Своя казна дарами не пополняется — для неё есть «братчина взнос».
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("UPDATE players SET menu = ? WHERE vk_id = ?",
                        ("keep:foreign:{}:{}".format(keep_now["x"], keep_now["y"]), va))
        await d.commit()
    out = await send(va, "дар дерево 100")
    assert "в свою казну" in out.lower(), out
    print("23. дар идёт караваном и доезжает до казны: OK")

    # 15. «Назад» с чужой крепости возвращает на тот же кадр карты.
    await send(ve, "крепость осмотреть {} {}".format(keep_now["x"], keep_now["y"]))
    out = await send(ve, "Назад")
    assert "Карта мира" in out, out
    # Своя крепость стоит на карте под своим именем — как и чужая, а не
    # ступенью: ступень зовётся только в меню братчины.
    m = await send_full(va, "карта")
    board = labels(m)
    own = next((l for l in board if l.startswith(KEEP_MARK + " ")
                and "(" in l and keep_now["name"] in l), None)
    assert own, board
    out = await send(va, own)
    assert keep_now["name"] in out and "🏗 Здания" in out, out
    print("24. «Назад» с чужой крепости и своя кнопка на карте: OK")

    # 26. Поход на чужую крепость идёт обычным маршем, а братчина узнаёт о нём
    # заранее — как город узнаёт о рати из game/meet.
    await db.set_army(vd, {"melee": 400, "carrier": 50})
    out = await send(vd, "атака {} {}".format(keep_now["x"], keep_now["y"]))
    # Планировщик крепости — только факты: цель и войско, что стоит дома.
    # Вид похода стоит кнопкой, и он же проверяется следующим шагом.
    assert "Цель: крепость" in out and "Доступно войска" in out, out
    assert "несёт" not in out, out
    # «Назад» с планировщика ведёт к карточке крепости, а не в пустоту:
    # города на этой клетке нет, и раньше прилетало «больше нет города».
    out = await send(vd, "Назад")
    assert "больше нет города" not in out, out
    assert keep_now["name"] in out and "Кладовая" in out, out
    out = await send(vd, "⚔ поход всей армией {} {}".format(keep_now["x"], keep_now["y"]))
    assert "Поход на крепость" in out, out
    siege = await last_march(vd, "attack")
    assert siege is not None and siege["target_kind"] == "keep", siege
    assert int(siege["target_id"]) == int(clan["id"]), siege
    news = await db.get_notifications(va)
    assert any("идёт рать" in (n.get("text") or "") for n in news), news
    assert "Идёт рать" in await send(va, "крепость")
    # Эту рать со счетов снимаем: дальше проверяем подмогу и штурм, а не её.
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("DELETE FROM marches WHERE vk_id = ?", (vd,))
        await d.commit()
    print("26. поход на крепость и весть братчине: OK")

    # 27. Своя крепость — не цель даже со всей ратью.
    out = await send(va, "⚔ поход всей армией {} {}".format(keep_now["x"], keep_now["y"]))
    assert "твоей братчины" in out, out
    print("27. на свою крепость не идут: OK")

    # 28. Подмога встаёт в крепости гарнизоном — той же ратью, что держит город.
    await db.add_army(vc, "melee", 300)
    compose = await send(vc, "🛡 Подмога {} {}".format(keep_now["x"], keep_now["y"]))
    assert "крепость «{}".format(keep_now["name"]) in compose, compose
    # «Назад» с состава подмоги ведёт на экран крепости (для её братчины —
    # свой): на клетке крепости города нет, и «больше нет города» — ошибка.
    out = await send(vc, "Назад")
    assert "больше нет города" not in out, out
    assert keep_now["name"] in out and "Вместимость Скрижали" in out, out
    await send(vc, "🛡 подмога всей армией {} {}".format(keep_now["x"], keep_now["y"]))
    aid = await last_march(vc, "reinforce")
    assert aid is not None, "подмоги нет"
    await arrive_march(aid["id"])
    stands = await db.get_garrisons_at(int(keep_now["x"]), int(keep_now["y"]))
    assert any(int(g["owner_vk_id"]) == vc for g in stands), stands
    print("28. подмога встаёт гарнизоном в крепости: OK")

    # 29. С подмогой крепость отбивается: малая рать уходит ни с чем.
    chest_before = (await treasury(clan["id"]))["wood"]
    await db.set_army(vd, {"melee": 5})
    out = await send(vd, "⚔ поход всей армией {} {}".format(keep_now["x"], keep_now["y"]))
    small = await last_march(vd, "attack")
    assert small is not None, out
    await arrive_march(small["id"])
    assert (await treasury(clan["id"]))["wood"] == chest_before, "малая рать вынесла казну"
    print("29. крепость держится подмогой: OK")

    # 30. Без подмоги крепость — открытые ворота: казна уходит частью, а
    # добыча едет домой обозом и сдаётся только по возвращении.
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("DELETE FROM garrisons WHERE x = ? AND y = ?",
                        (keep_now["x"], keep_now["y"]))
        await d.commit()
    await set_treasury(clan["id"], wood=4000)
    vd_before = int((await db.get_player(vd))["wood"])
    await db.set_army(vd, {"melee": 600})
    out = await send(vd, "⚔ поход всей армией {} {}".format(keep_now["x"], keep_now["y"]))
    big = await last_march(vd, "attack")
    assert big is not None, out
    await arrive_march(big["id"])
    chest = await treasury(clan["id"])
    assert chest["wood"] < 4000, chest            # казну вынесли
    home = await last_march(vd, "return")
    assert home is not None and int((home.get("loot") or {}).get("wood", 0)) > 0, home
    assert int((await db.get_player(vd))["wood"]) == vd_before   # в пути — ещё не дома
    await arrive_march(home["id"])
    assert int((await db.get_player(vd))["wood"]) > vd_before
    print("30. пустая крепость берётся походом, добыча едет домой: OK")

    # 31. Дозор о чужой крепости: ступень, стена словом, кладовая и подмога.
    from game.keep_war import scout_lines
    lines = "\n".join(await scout_lines(vd, keep_now, detail=True))
    assert "крепость братчины" in lines and "Стена" in lines, lines
    assert "Кладовая" in lines and "Подмоги нет" in lines, lines
    await db.add_army(vd, "flying", 10)          # птицы есть — разведка возможна
    out = await send(vd, "разведка {} {}".format(keep_now["x"], keep_now["y"]))
    assert "Птицы взлетели" in out, out
    print("31. дозор о чужой крепости: OK")

    # 32. Общий поход из крепости: дружина сходится в ней, а по сроку выходит
    # оттуда на цель одной ратью —, и бой ведёт тот же движок сбора.
    from game import campaign as campaign_mod
    enemy = await db.get_player(vd)
    ex, ey = int(enemy["map_x"]), int(enemy["map_y"])
    for vk in (va, vb):
        await db.set_army(vk, {"melee": 60, "healer": 10, "carrier": 10})
    assert "ведёт чин" in await send(vc, "сбор крепость {} {}".format(ex, ey))
    mine = await db.get_player(va)
    out = await send(va, "сбор крепость {} {}".format(mine["map_x"], mine["map_y"]))
    assert "твоей братчины" in out, "сбор на свой город"
    out = await send(va, "сбор крепость {} {}".format(ex, ey))
    assert "Сбор в крепости «Преславль»" in out and "в пути" in out, out
    out = await send(vb, "сбор")
    assert "Сбор в крепости" in out and "До выступления" in out, out
    march_va = await last_march(va, campaign_mod.GATHER_KIND)
    assert march_va, "рать главы не вышла к крепости"
    assert (int(march_va["x"]), int(march_va["y"])) == (int(keep_now["x"]), int(keep_now["y"]))
    await arrive_march(march_va["id"])
    joined = await send(vb, "сбор в бой")
    assert "в пути" in joined, joined            # рать пошла к крепости маршем
    march_vb = await last_march(vb, campaign_mod.GATHER_KIND)
    assert march_vb and (int(march_vb["x"]), int(march_vb["y"])) == (int(keep_now["x"]), int(keep_now["y"])), march_vb
    await arrive_march(march_vb["id"])
    campaign = await db.get_campaign(clan["id"])
    assert len(campaign["contributions"]) == 2, campaign["contributions"]
    # Срок вышел — дружина выступает из крепости к цели.
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("UPDATE clan_campaigns SET arrive_at = 0")
        await d.commit()
    for due in await db.pop_due_campaigns(int(time.time())):
        await campaign_mod.strike(due)
    rally = await db.get_rally(clan["id"])
    assert rally and (int(rally["x"]), int(rally["y"])) == (ex, ey), dict(rally or {})
    legs = []
    for vk in (va, vb):
        legs += [m for m in await db.get_marches(vk)
                 if m["kind"] == campaign_mod.OUT_KIND]
    assert len(legs) == 2, legs
    for leg in legs:
        await arrive_march(leg["id"])
    assert len((await db.get_rally(clan["id"]))["contributions"]) == 2
    # Бой у цели — тот же ратный сбор: доли бьются и уходят домой.
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("UPDATE rallies SET arrive_at = 0")
        await d.commit()
    for due in await db.pop_due_rallies(int(time.time())):
        await game_main.resolve_rally(due)
    assert await db.get_rally(clan["id"]) is None, "сбор у цели не разошёлся"
    print("32. общий поход: сбор в крепости и выход дружины из неё: OK")

    # 33. Отмена общего похода возвращает и дружину, и рати в пути.
    for vk in (va, vb):
        await db.set_army(vk, {"melee": 40})
    await send(va, "сбор крепость {} {} 20".format(ex, ey))
    await send(vb, "сбор в бой")
    moving = await last_march(vb, campaign_mod.GATHER_KIND)
    out = await send(va, "🚫 Отменить сбор")
    assert "Сбора нет" in out, out
    assert await db.get_campaign(clan["id"]) is None
    assert not [m for m in await db.get_marches(vb)
                if m["kind"] == campaign_mod.GATHER_KIND], "рать осталась в пути"
    assert sum((await db.get_army(vb)).values()) == 40, "войско не вернулось"
    print("33. отмена общего похода возвращает войско: OK")

    # 34. Казна братчины конечна: её держит «Склад», и без него в кладовую
    # влезает 20 000 каждого ресурса — меньше амбаров города, пока склад стоит.
    assert clan_store_cap({}) == CLAN_STORE_BASE, clan_store_cap({})
    city_max = city_storage_cap({"kleti": {"level": 10}}, {"zhitnitsa"})
    assert clan_store_cap({"sklad": 10}) > city_max, \
        "склад братчины не перерос амбары города: {} против {}".format(
            clan_store_cap({"sklad": 10}), city_max)
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("UPDATE clan_keeps SET science_points = 2000, tech_code = NULL,"
                        " build_code = NULL WHERE clan_id = ?", (clan["id"],))
        await d.commit()
    # Склад — первое дело Заставы: ячейку он не занимает, цена 1000 очков.
    out = await send(va, "крепость изучить Склад")
    assert "Склад" in out and "1000" in out, out
    await make_due("tech_ready_at")
    await send(va, "крепость")  # ленивое закрытие исследования на экране
    await set_treasury(clan["id"], wood=4000, stone=4000, gold=4000, grain=4000, iron=4000)
    out = await send(va, "крепость поставить Склад")
    assert "Склад" in out, out
    await make_due("build_ready_at")
    await send(va, "крепость")
    built = await db.get_keep_built(clan["id"])
    assert int(built.get("sklad", 0)) == 1, built
    cap_with_sklad = CLAN_STORE_BASE + CLAN_STORE_PER_LEVEL
    assert clan_store_cap(built) == cap_with_sklad, built
    print("34. склад поднял потолок казны: OK")

    # 35. Потолок держит все входы: взнос обрезается, десятина при полной казне
    # остаётся добытчику, а дар караваном возвращается дарителю.
    await set_treasury(clan["id"], gold=cap_with_sklad)
    out = await send(va, "братчина казна")
    assert "Вместимость кладовой: {}".format(cap_with_sklad) in out, out
    out = await send(va, "братчина взнос золото 100")
    assert "полна" in out, out
    assert int((await treasury(clan["id"]))["gold"]) == cap_with_sklad
    tithe, _left = await db.apply_robbery_loot(va, {"gold": 100})
    assert tithe == {}, tithe
    lost = await db.clan_add_gift(clan["id"], {"gold": 500}, vb, "потолок казны")
    assert lost == {"gold": 500}, lost
    print("35. потолок казны держит взнос, десятину и дар: OK")

    # 36. Взнос больше свободного места принимается частью, остаток остаётся
    # у игрока: казна не переполняется, а добро не сгорает.
    await set_treasury(clan["id"], gold=cap_with_sklad - 1)
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("UPDATE players SET gold = 100 WHERE vk_id = ?", (va,))
        await d.commit()
    out = await send(va, "братчина взнос золото 100")
    assert "ушло 1 из 100" in out, out
    assert int((await treasury(clan["id"]))["gold"]) == cap_with_sklad
    assert int((await db.get_player(va))["gold"]) == 99
    print("36. взнос сверх потолка принят частью: OK")

    # 37. Гарнизон крепости: кнопка называет стоящие рати и их хозяев, а
    # «Отправить гарнизон» шлёт своих маршем подмоги — он и встаёт в крепости.
    keep_now = await db.get_keep(clan["id"])
    kx, ky = int(keep_now["x"]), int(keep_now["y"])
    out = await send(va, "🛡 Гарнизон")
    assert "Гарнизон крепости" in out and "Гарнизона в крепости нет" in out, out
    await db.add_garrison(vb, kx, ky, {"melee": 7})
    out = await send(va, "🛡 Гарнизон")
    assert "Стоит подмога от «Старшина»" in out, out
    assert "Пехота ×7" in out, out
    assert "Твой гарнизон здесь" not in out, out      # это рать старшины
    # Свою рать каждый видит своей — та же клетка, другой глаз.
    out = await send(vb, "🛡 Гарнизон")
    assert "Твой гарнизон здесь" in out and "Пехота ×7" in out, out
    # «Отправить гарнизон» открывает тот же выбор состава, что и подмога.
    await db.set_army(vb, {"melee": 10})
    out = await send(vb, "🛡 Отправить гарнизон")
    assert "Подмога" in out and "Доступно войска" in out, out
    out = await send(vb, "подмога {} {} пехота 10".format(kx, ky))
    assert "Подмога" in out, out
    sent_march = await last_march(vb, "reinforce")
    assert sent_march and (int(sent_march["x"]), int(sent_march["y"])) == (kx, ky), \
        sent_march
    await arrive_march(sent_march["id"])
    standing = [g for g in await db.get_garrisons_at(kx, ky)
                if int(g["owner_vk_id"]) == vb]
    assert any(int(g["army"].get("melee", 0)) == 10 for g in standing), standing
    out = await send(va, "🛡 Гарнизон")
    assert "Пехота ×17" in out, out                     # 7 стояло + 10 пришло
    print("37. гарнизон крепости виден и пополняется кнопками: OK")

    # 11. Роспуск братчины уносит крепость с карты.
    await send(va, "братчина распустить подтвердить")
    assert await db.get_keep(clan["id"]) is None, "крепость пережила братчину"
    async with aiosqlite.connect(db.DB_PATH) as d:
        cur = await d.execute("SELECT COUNT(*) FROM clan_keep_built WHERE clan_id = ?",
                              (clan["id"],))
        assert (await cur.fetchone())[0] == 0, "отстроенное пережило братчину"
    print("25. роспуск братчины снимает крепость: OK")

    print("Замок братчины: все проверки пройдены")


asyncio.run(main())
