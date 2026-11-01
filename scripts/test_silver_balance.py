# -*- coding: utf-8 -*-
"""Баланс серебра: варницы — его источник, стоки — его расход.

Серебро задумано донат-валютой, но лилось из всех PvE-дыр, свитки стоили 3–4
при доходе варницы до 8.6 в час, а стоков почти не было: за промыслы тогда
никто не дрался. Здесь стерегутся четыре правила нового баланса:

  * курганы, набеги, события и патруль серебра почти не дают;
  * доход варницы — 0.8/ч без тира (тир — это крепость охраны), и вдвое
    меньше, если владение стоит без своего гарнизона;
  * в мире всего пять серебряных владений, и занятые считаются наравне
    с ничейными: раньше после разбора пятерых рождались следующие пять;
  * серебро есть куда тратить — свитки, продление обычных владений, стройка;
  * промысел продлить нельзя, и найм за серебро не ускоряют.
"""
import asyncio
import os
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import aiosqlite

import db
from game import scrolls


class FakeMsg:
    """Заглушка сообщения ВК: ловим текст ответа и клавиатуру."""

    def __init__(self):
        self.texts = []
        self.keys = []

    async def answer(self, text, keyboard=None):
        self.texts.append(text)
        self.keys.append(keyboard or "")


async def _card_text(vk_id: int, x: int, y: int) -> str:
    """Текст карточки владения."""
    from screens.estates import handle_estate_card
    box = FakeMsg()
    await handle_estate_card(box, dict(await db.get_player(vk_id)), x, y)
    return box.texts[0] if box.texts else ""


async def _card_kb(vk_id: int, x: int, y: int) -> str:
    """Клавиатура карточки владения — в читаемом виде (кириллица не в \\uXXXX)."""
    import json
    from screens.estates import handle_estate_card
    box = FakeMsg()
    await handle_estate_card(box, dict(await db.get_player(vk_id)), x, y)
    raw = box.keys[0]
    try:
        return json.dumps(json.loads(raw), ensure_ascii=False)
    except (TypeError, ValueError):
        return str(raw)
from game.estates import (
    ESTATE_TYPES, SILVER_ESTATE_CAP, TYPE_BY_CODE, estate_income,
    estate_tier_income, HOLD_EXTEND_COST, HOLD_EXTEND_SEC,
)
from game.kurgans import SILVER_SMALL_CHANCE, TIERS, resolve_expedition
from game.raids import resolve_raid


async def main() -> int:
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "silver_balance.db")
    await db.init_db()
    now = int(time.time())

    # 1. Серебро из курганов: шанс 2%, и то одна монета — не 15% и не три.
    assert SILVER_SMALL_CHANCE <= 0.02, SILVER_SMALL_CHANCE
    rolls = [resolve_expedition(TIERS[2], {"melee": 40}, 10)["silver"] for _ in range(600)]
    assert max(rolls) <= 1, f"из кургана выпало {max(rolls)} серебра"
    got = sum(1 for v in rolls if v)
    print(f"1. курганы: {got} находок серебра на 600 прогонов (шанс {SILVER_SMALL_CHANCE:.0%}, макс {max(rolls)})")
    assert got < 40, got

    # 2. Набег ватаги серебра не приносит вовсе.
    report = resolve_raid(500, 10)
    assert "silver_trophy" not in report, report.keys()
    from game import balance as bal
    assert not hasattr(bal, "SILVER_TROPHY_CHANCE"), "шанс трофея всё ещё в балансе"
    print("2. набег ватаги: трофея серебра нет ни в отчёте, ни в балансе")

    # 3. Доход варницы: 0.8/ч, тиром не множится (тир — это охрана владения).
    varn = TYPE_BY_CODE["varnitsa"]
    incomes = {t: estate_tier_income(varn, t) for t in (1, 2, 3)}
    assert set(incomes.values()) == {0.8}, incomes
    common = TYPE_BY_CODE["vyrubka"]
    assert estate_tier_income(common, 3) > estate_tier_income(common, 1), "у обычных владений тир обязан значить"
    print(f"3. варница: I/II/III тир — {incomes}, обычная вырубка I->III: "
          f"{estate_tier_income(common, 1)} → {estate_tier_income(common, 3)}")

    # 4. Владение без своего гарнизона даёт половину.
    estate = {"type": "varnitsa", "tier": 3, "x": 40, "y": 40}
    assert estate_income([estate], garrison_cells=set()).get("silver") == 0.4
    assert estate_income([estate], garrison_cells={(40, 40)}).get("silver") == 0.8
    print("4. варница III тира: без гарнизона 0.4/ч, со своим 0.8/ч")

    # 5. В мире пять промыслов, и занятые считаются вместе с ничейными.
    vk = 999700
    await db.create_player(vk, "Солевар", "polyane")
    # Клетки — по разным локациям: в одной 10×10 держат не больше трёх владений.
    made = 0
    for i in range(10):
        if await db.create_wild_estate(15 + i * 10, 15, "varnitsa", 1, now + 86400):
            made += 1
    assert made == 10, made
    assert await db.count_silver_estates(now) == 10
    assert await db.count_wild_silver_estates(now) == 10
    # Забираем пять в свои руки — счёт не падает: промыслы не размножаются.
    for e in (await db.get_estates_in_area(0, 0, 199, 199))[:5]:
        await db.claim_estate(e["id"], vk)
    assert await db.count_silver_estates(now) == 10, "занятые промыслы выпали из счёта мира"
    assert await db.count_wild_silver_estates(now) == 5
    print(f"5. промыслов в мире {await db.count_silver_estates(now)} (пять заняты, пять диких),"
          f" лимит {SILVER_ESTATE_CAP}")

    # 5б. Захваченный промысел не живёт по чужому сроку: раньше он мог
    # исчезнуть через час после боя, а на клетке появлялось другое владение.
    claimed_silver = [e for e in await db.get_estates(vk)
                      if e["type"] in ("varnitsa", "solyanaya_varnitsa")]
    assert claimed_silver, "после захвата у игрока нет промыслов"
    assert all(e.get("expires_at") is None for e in claimed_silver), claimed_silver
    print("5б. у захваченных промыслов срока нет")

    # 5в. Даже старая запись с уже прошедшим сроком не удаляется у владельца.
    short_id = await db.create_wild_estate(180, 180, "varnitsa", 1, now + 100)
    assert short_id
    assert await db.claim_estate(short_id, vk)
    army_before = dict(await db.get_army(vk))
    await db.add_garrison(vk, 180, 180, {"melee": 5})
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("UPDATE estates SET expires_at = ? WHERE id = ?", (now - 1, short_id))
        await d.commit()
    await db.expire_estates(now)
    async with aiosqlite.connect(db.DB_PATH) as d:
        cur = await d.execute("SELECT vk_id, type FROM estates WHERE id = ?", (short_id,))
        row = await cur.fetchone()
    assert row == (vk, "varnitsa"), row
    assert dict(await db.get_army(vk)) == army_before, "гарнизон вернулся без причины"
    print("5в. просроченный промысел у владельца остался, гарнизон на месте")

    # 5г. Набег ватаги не трогает промысел. Обычную дачу разорить может.
    #     Гарнизон возвращается домой, а не исчезает вместе со строкой в базе.
    raid_vk = 999701
    await db.create_player(raid_vk, "ТестНабега", "polyane")
    salt_id = await db.create_wild_estate(190, 190, "varnitsa", 1, now + 86400)
    assert salt_id and await db.claim_estate(salt_id, raid_vk)
    assert await db.remove_random_estate(raid_vk) is None, "набег разорил промысел"
    assert (await db.get_estate_at(190, 190))["type"] == "varnitsa"
    wood_id = await db.create_wild_estate(192, 192, "vyrubka", 1, now + 86400)
    assert wood_id and await db.claim_estate(wood_id, raid_vk)
    await db.add_garrison(raid_vk, 192, 192, {"melee": 7})
    army_before_raid = (await db.get_army(raid_vk)).get("melee", 0)
    lost = await db.remove_random_estate(raid_vk)
    assert lost and lost["type"] == "vyrubka", lost
    assert lost["returned_army"] == {"melee": 7}, lost
    assert (await db.get_army(raid_vk)).get("melee", 0) == army_before_raid + 7
    assert await db.get_estate_at(192, 192) is None
    from game.raids import format_estate_loss
    loss_text = format_estate_loss(lost)
    assert "Вырубка" in loss_text and "(192, 192)" in loss_text, loss_text
    assert "пехота ×7" in loss_text, loss_text
    print(f"5г. набег: промысел цел; вырубка разорена, гарнизон вернулся. Весть: «{loss_text.splitlines()[0]}»")

    # 6. Стоки: свиток стоит вчетверо-впятеро дороже прежних 3–4, а стройка
    #    и продление обычной дачи берут серебро.
    prices = {s.code: s.cost for s in scrolls.SCROLLS}
    assert min(prices.values()) >= 12, prices
    assert scrolls.speedup_cost(60) == 1 and scrolls.speedup_cost(3700) == 2
    assert scrolls.speedup_cost(0) == 1
    assert HOLD_EXTEND_SEC == 7 * 86400 and HOLD_EXTEND_COST >= 3
    print(f"6. цены свитков {prices}; стройка: час — 1, 3700 с — 2; продление — {HOLD_EXTEND_COST} за неделю")

    # 7. Продление двигает срок обычной дачи, а списание — из казны игрока.
    #    Промысел — наоборот: его не продлевают. Это не запрет в базе, а
    #    ответ экрана: игрок получает отказ и серебро остаётся целым.
    common_id = await db.create_wild_estate(30, 120, "vyrubka", 1, now + 1000)
    assert common_id
    await db.claim_estate(common_id, vk)
    async with aiosqlite.connect(db.DB_PATH) as d:
        cur = await d.execute("SELECT expires_at FROM estates WHERE id = ?", (common_id,))
        claimed_left = (await cur.fetchone())[0]
    # Захват не оставляет чужой остаток: дача начинает жить хотя бы неделю.
    assert claimed_left >= now + HOLD_EXTEND_SEC - 5, (claimed_left, now)
    short = now + 1000
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("UPDATE estates SET expires_at = ? WHERE id = ?", (short, common_id))
        await d.execute("UPDATE players SET silver = 10 WHERE vk_id = ?", (vk,))
        await d.commit()
    assert await db.spend_resources(vk, {"silver": HOLD_EXTEND_COST})
    await db.extend_estate(common_id, HOLD_EXTEND_SEC)
    async with aiosqlite.connect(db.DB_PATH) as d:
        d.row_factory = aiosqlite.Row
        cur = await d.execute("SELECT expires_at FROM estates WHERE id = ?", (common_id,))
        after = (await cur.fetchone())["expires_at"]
    assert after >= short + HOLD_EXTEND_SEC - 2, (short, after)
    print(f"7. обычная дача: после захвата не меньше недели, продление {short} → {after} "
          f"(+{after - short} с), казна {dict(await db.get_player(vk))['silver']}")

    # 7б. Промысел продлить нельзя — и серебро за отказ не списывается.
    from screens.estates import handle_estate_extend
    silver_estate = (await db.get_estates(vk))[0]
    assert silver_estate["type"] in ("varnitsa", "solyanaya_varnitsa"), silver_estate["type"]
    before = dict(await db.get_player(vk))["silver"]
    box = FakeMsg()
    await handle_estate_extend(box, dict(await db.get_player(vk)), silver_estate["x"], silver_estate["y"])
    after_silver = dict(await db.get_player(vk))["silver"]
    assert after_silver == before, (before, after_silver)
    assert box.texts == ["Это владение продлить нельзя."], box.texts
    print(f"7б. промысел: «{box.texts[0]}» — серебро на месте ({after_silver})")

    # 7в. На карточке промысла кнопки продления нет, а на обычной даче — есть:
    #     игрок не должен видеть то, чего ему не дадут.
    from screens.estates import handle_estate_card
    kb_silver = await _card_kb(vk, silver_estate["x"], silver_estate["y"])
    kb_common = await _card_kb(vk, 30, 120)
    assert "Продлить владение" not in kb_silver, "на промысле всё ещё есть кнопка продления"
    assert "Продлить владение" in kb_common, "на обычной даче нет кнопки продления"
    silver_text = await _card_text(vk, silver_estate["x"], silver_estate["y"])
    assert "Промысел не истекает." in silver_text, silver_text
    assert "держат гарнизоном" not in silver_text, silver_text
    print("7в. кнопка «Продлить владение» есть у обычной дачи и нет у промысла; "
          "карточка говорит, что промысел не истекает")

    # 8. Стройку можно достроить за серебро: срок встаёт на «сейчас», и sweeper
    #    закрывает работу — игрок видит результат, а не ждёт очереди. Найм
    #    за серебро не ускоряют: очереди найма идут своим ходом.
    await db.start_construction(vk, "izby", 1, now + 3600)
    assert await db.speed_up_construction(vk, "izby")
    done = await db.finish_constructions(vk, int(time.time()))
    assert "izby" in done, done
    from screens import army as army_screen
    assert not hasattr(army_screen, "handle_speed_up_hire"), "найм всё ещё ускоряется за серебро"
    from screens import commands as commands_screen
    help_text = commands_screen.INFO_HEAD + "".join(
        text for _key, _label, text in commands_screen.INFO_SECTIONS)
    assert "ускорить найм" not in help_text, "справка всё ещё обещает ускорение найма"
    print("8. «достроить»: работа встаёт сейчас и закрывается сама; ускорения найма нет ни в коде, ни в справке")

    print("\nТЕСТЫ БАЛАНСА СЕРЕБРА ПРОЙДЕНЫ")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
