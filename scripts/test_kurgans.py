import asyncio
import tempfile
import os
import random
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import aiosqlite

import db
from game.kurgans import TIERS, carry_capacity, format_report, resolve_expedition


async def reset(vk):
    async with aiosqlite.connect(db.DB_PATH) as d:
        for t in ("players", "buildings", "armies", "trainings", "sciences",
                  "researches", "expeditions", "artefacts"):
            await d.execute(f"DELETE FROM {t} WHERE vk_id=?", (vk,))
        await d.commit()


async def main():
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_kurgans.db")
    await db.init_db()
    vk = 999004
    await reset(vk)
    await db.create_player(vk, "Тест", "vyatichi")

    army = {"melee": 5, "carrier": 2}
    for slot, cnt in army.items():
        await db.add_army(vk, slot, cnt)

    cap = carry_capacity(army)
    # Грузоподъёмность — сумма по родам: 5 пеших ×10 + 2 обозника ×120.
    assert cap == 5 * 10 + 2 * 120, cap
    print("1. вместимость обоза с обозниками:", cap)

    t1 = TIERS[0]
    await db.start_expedition(vk, 1, int(time.time()) + 5, army=army)
    active = await db.get_expedition(vk)
    assert active["tier"] == 1
    print("2. экспедиция стартовала")

    early = await db.finish_expeditions_due(int(time.time()), vk)
    assert early == []
    print("3. раньше срока не завершается")

    done = await db.finish_expeditions_due(int(time.time()) + 10, vk)
    # Новый контракт: список словарей с составом армии и координатами.
    assert len(done) == 1, done
    assert done[0]["vk_id"] == vk and done[0]["tier"] == 1, done
    assert done[0]["army"] == army, done
    assert await db.get_expedition(vk) is None
    print("4. экспедиция завершена")

    random.seed(42)
    # Серебро в курганах — редкость (2%, и то одна монета): раскопок нужно
    # много, чтобы оно вообще попалось. Раньше хватало двухсот.
    reports = [resolve_expedition(t1, army, 0) for _ in range(2000)]
    silvers = {r["silver"] for r in reports}
    assert silvers <= {0, 1}, silvers
    loots = [sum(r["resources"].values()) for r in reports if r["resources"]]
    # Потолок — грузоподъёмность отряда; +1 даёт гарантированное золото,
    # которое движок добавляет поверх обоза (только если его не выпало в комнате).
    assert all(v <= cap + 1 for v in loots), max(loots)
    artefact_rate = sum(1 for r in reports if r["artefact"]) / len(reports)
    silver_rate = sum(1 for r in reports if r["silver"]) / len(reports)
    assert silver_rate < 0.05, silver_rate
    print(f"5. 2000 раскопок: серебро {sorted(silvers)} в {silver_rate:.1%} находок, "
          f"макс добыча {max(loots)}, артефакты {artefact_rate:.0%}")

    big = TIERS[2]
    small_army = {"melee": 1}
    risky = [resolve_expedition(big, small_army, 0) for _ in range(300)]
    loss_rate = sum(1 for r in risky if r["losses"]) / len(risky)
    assert loss_rate > 0.3, loss_rate
    print(f"6. малое войско у царского кургана: потери в {loss_rate:.0%} случаев")

    report = next(r for r in reports if r["silver"] > 0 and r["resources"])
    await db.apply_expedition_rewards(vk, report)
    p = await db.get_player(vk)
    assert p["silver"] >= report["silver"]
    for res_name, amount in report["resources"].items():
        assert p[res_name] >= amount - 400
    print(f"7. награда применена: серебро={p['silver']}, отчёт:\n{format_report(report)}")

    lucky = next((r for r in reports if r["artefact"]), None)
    if lucky:
        await db.apply_expedition_rewards(vk, lucky)
        arts = await db.get_artefacts(vk)
        print(f"8. артефакты после находки: {arts}")
    else:
        arts = await db.get_artefacts(vk)
        print(f"8. артефактов в этой серии не выпало, артефакты: {arts}")

    # 9. Десятина: 10% добычи кургана уходит в казну братчины и видна в отчёте.
    await db.create_clan(vk, "Дружина")
    clan = await db.get_member_clan(vk)
    gold_before = (await db.get_clan(clan["id"]))["gold"] or 0
    rep = resolve_expedition(TIERS[0], army, 0)
    rep["resources"] = {"gold": 200}
    rep["silver"] = 5
    rep["losses"] = {}
    await db.apply_expedition_rewards(vk, rep)
    txt = format_report(rep)
    assert "Десятина" in txt and "золото ×20" in txt, txt
    gold_after = (await db.get_clan(clan["id"]))["gold"] or 0
    assert gold_after == gold_before + 20, (gold_before, gold_after)
    print("9. десятина с добычи кургана видна в отчёте и уходит в казну: OK")

    # 10. В личку идёт короткая весть (исход, добыча и потери), а полная
    # (описание находки, вышедшие лекарями) ложится в «Вести» — как у боёв.
    rich = dict(rep, artefact="obereg_rod", losses={"melee": 2}, saved={"melee": 1})
    short = format_report(rich, brief=True)
    long_ = format_report(rich)
    assert "🧿 Найдена находка: «Оберег рода»" in short, short
    assert "+2% ко всей добыче" not in short, short           # описание — в летописи
    assert "💚" not in short and "💚" in long_, (short, long_)
    assert "⚔ Выбыло из строя: 3" in long_, long_
    assert "Выбыло из строя" not in short, short
    assert "⚔ Потери:" in short and "пехота −2" in short, short
    assert len(short.splitlines()) < len(long_.splitlines()), (short, long_)

    # Живой прогон: тик отправляет короткую весть, а полную кладёт в летопись.
    import main as m
    await db.start_expedition(vk, 1, int(time.time()) - 1,
                              {"melee": 30, "carrier": 20, "healer": 8}, 51, 52)
    await m._bg_tick_player(vk)
    note = next(n for n in await db.get_notifications(vk)
                if n["text"].startswith("⛏"))
    entry = next(h for h in await db.get_history(vk) if h["kind"] == "expedition")
    assert entry.get("full_text"), entry
    assert "💚" not in note["text"], note["text"]
    assert note["text"].splitlines()[0] == entry["full_text"].splitlines()[0], (note, entry)
    assert len(note["text"].splitlines()) <= len(entry["full_text"].splitlines()), (note, entry)
    print("10. в личку — короткая весть, в «Вестях» — полная: OK")

    await reset(vk)
    print("\nТЕСТЫ КУРГАНОВ ПРОЙДЕНЫ")


asyncio.run(main())

