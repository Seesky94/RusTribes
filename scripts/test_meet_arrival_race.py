# -*- coding: utf-8 -*-
"""Встречный бой и чужой поход: одно разрешение на двоих.

Бой в поле длится десятки `await`. Всё это время чужая рать уже могла созреть
и уехать домой своим ходом (`march_sweeper`) — или её мог забрать перехватчик.
Раньше исход заявки на чужой поход не проверялся: остатки разбитой рати уезжали
домой вторым рейсом, а игрок читал в вести про задержку, которой в базе уже нет.

Теперь встречный бой держит чужой поход за собой (`db.claim_march`: срок
отодвигается на время сечи) и проверяет исход правки строки: нет строки — ни
остатков домой, ни выдуманной задержки, только честная весть.

Момент гонки здесь воспроизводится не по времени, а по событию: как только бой
приступил к расчёту, задачник тут же прогоняет свой проход (сдвинув часы вперёд),
а в «отбитом» сценарии у боя строку забирает кто-то другой.
"""
import asyncio
import os
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import db
import game.outcome as outcome_mod
import game.sweepers as sw
from game import messaging
from game import meet as meet_mod


DEF, ATK = 996001, 996002


def _t(army) -> int:
    return sum((army or {}).values())


async def _scenario(mode: str) -> dict:
    """Встречный бой одного боя защитника против идущей на город рати.

    mode: "hold"     — во время сечи задачник прогоняет свой проход;
          "snatched" — строку чужого похода забирает кто-то ещё (перехватчик);
          "normal"   — никто не мешает.
    """
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_meet_race.db")
    await db.init_db()

    for vk in (DEF, ATK):
        await db.create_player(vk, "Игрок{}".format(vk), "polyane")
    await db.set_coords(DEF, 10, 10)
    await db.set_coords(ATK, 30, 30)
    # Обе рати — в поле, город защитника пуст: считаем по всему войску.
    meet_army = {"melee": 700, "ranged": 200} if mode != "normal" else {"melee": 500, "ranged": 200}
    atk_army = {"melee": 300, "cavalry": 100} if mode != "normal" else {"melee": 420, "cavalry": 180}
    await db.set_army(DEF, {})
    await db.set_army(ATK, {})

    now = int(time.time())
    atk_march = await db.start_march(ATK, 10, 10, atk_army, now + 5,
                                     kind="attack", target_kind="city", target_id=DEF)
    atk_id = int(atk_march["id"] if isinstance(atk_march, dict) else atk_march)
    meet_march = await db.start_march(DEF, 10, 10, meet_army, now + 3000,
                                      kind="meet", target_kind="march", target_id=atk_id)
    meet_id = int(meet_march["id"] if isinstance(meet_march, dict) else meet_march)

    before = {DEF: await db.get_army(DEF), ATK: await db.get_army(ATK)}
    before_busy = {DEF: await db.get_army_busy(DEF), ATK: await db.get_army_busy(ATK)}
    before_total = {vk: _t(before[vk]) + _t(before_busy[vk]) for vk in (DEF, ATK)}
    assert before_total[DEF] == _t(meet_army) and before_total[ATK] == _t(atk_army), before_total

    sent, seen = [], {"returns": {DEF: [], ATK: []}, "swept_atk": [], "errors": [],
                      "losses": []}
    real_notify = messaging.notify
    real_return = db.schedule_return
    real_get_artefacts = db.get_artefacts
    real_apply = outcome_mod.apply_battle_outcome

    async def quiet_notify(vk_id, text, **kw):
        sent.append((int(vk_id), text))

    async def spy_return(vk_id, x, y, army, ready_at, loot=None, kind=None):
        seen["returns"][int(vk_id)].append(dict(army or {}))
        return await real_return(vk_id, x, y, army, ready_at, loot=loot, kind=kind)

    async def spy_apply(losses, **kw):
        seen["losses"].append({s: c for s, c in (losses or {}).items() if c})
        return await real_apply(losses, **kw)

    async def during_fight():
        """Что мир делает, пока рати сходятся: проход задачника и новые часы."""
        if mode == "hold":
            later = now + 300          # сеча затянулась: чужой срок давно настал
            for r in await db.finish_marches_due(later):
                if int(r.get("vk_id") or 0) == ATK:
                    seen["swept_atk"].append(r.get("kind"))
                try:
                    await sw._process_march(r)
                except Exception as exc:  # noqa: BLE001 — фиксируем, не падаем
                    seen["errors"].append(repr(exc))
        elif mode == "snatched":
            await db.delete_march_by_id(atk_id)   # строку забрал перехватчик

    fired = {"done": False}

    async def get_artefacts_then_race(vk_id):
        if not fired["done"]:
            fired["done"] = True
            await during_fight()
        return await real_get_artefacts(vk_id)

    messaging.notify = quiet_notify
    db.schedule_return = spy_return
    db.get_artefacts = get_artefacts_then_race
    outcome_mod.apply_battle_outcome = spy_apply
    try:
        meet = await db.get_march_by_id(meet_id)
        atk = await db.get_march_by_id(atk_id)
        assert meet and atk, "рати не вышли в поле"
        await meet_mod._fight_meet(dict(meet), dict(atk), 10, 10, now)
    finally:
        messaging.notify = real_notify
        db.schedule_return = real_return
        db.get_artefacts = real_get_artefacts
        outcome_mod.apply_battle_outcome = real_apply

    after = {}
    for vk in (DEF, ATK):
        after[vk] = _t(await db.get_army(vk)) + _t(await db.get_army_busy(vk))
    return {
        "mode": mode,
        "before_total": before_total,
        "after_total": after,
        "returns": seen["returns"],
        "swept_atk": seen["swept_atk"],
        "losses": seen["losses"],
        "errors": seen["errors"],
        "atk_march": await db.get_march_by_id(atk_id),
        "def_sent": [t for v, t in sent if v == DEF],
        "atk_sent": [t for v, t in sent if v == ATK],
    }


async def main():
    # 1. Сеча затянулась, чужой срок настал. Бой держит поход за собой: задачник
    #    его не забирает, остатки едут домой ровно один раз, и всё сходится
    #    с потерями движка.
    r = await _scenario("hold")
    assert not r["swept_atk"], ("задачник забрал чужой поход из-под боя", r["swept_atk"])
    assert not r["errors"], r["errors"]
    assert r["atk_march"] is None, ("разбитый поход остался в базе", r["atk_march"])
    assert len(r["returns"][ATK]) == 1, ("остатки уехали домой не один раз", r["returns"][ATK])
    assert len(r["returns"][DEF]) == 1, ("вылазка вернулась не один раз", r["returns"][DEF])
    a_loss, d_loss = r["losses"][0], r["losses"][1]
    assert r["after_total"][ATK] == r["before_total"][ATK] - _t(a_loss), (
        "войско атакующего не сошлось с потерями движка", r)
    assert r["after_total"][DEF] == r["before_total"][DEF] - _t(d_loss), (
        "войско защитника не сошлось с потерями движка", r)
    print("1. бой держит чужой поход: задачник его не забрал, остатки — один раз: OK")

    # 2. Строку чужого похода забрал кто-то ещё. Остатков домой не отправляем:
    #    это их рейс, а весть говорит правду, а не про задержку.
    r = await _scenario("snatched")
    assert r["returns"][ATK] == [], ("остатки уехали вторым рейсом", r["returns"][ATK])
    assert r["atk_march"] is None, r["atk_march"]
    assert any("разрешён раньше" in t for t in r["atk_sent"]), (
        "атакующему не сказали, что его поход уже разрешён", r["atk_sent"])
    assert not any("задержалась" in t for t in r["atk_sent"]), (
        "игроку обещали задержку, которой в базе нет", r["atk_sent"])
    assert any("ушёл своим ходом" in t for t in r["def_sent"]), (
        "защитнику не сказали, что бой на поход уже не повлиял", r["def_sent"])
    assert len(r["returns"][DEF]) == 1, ("вылазка вернулась не один раз", r["returns"][DEF])
    print("2. чужую строку забрали: ни остатков вторым рейсом, ни выдуманной задержки: OK")

    # 3. Обычная встреча: победившая рать идёт дальше (с задержкой), разбитая
    #    едет домой, и оба войска сходятся с потерями движка.
    r = await _scenario("normal")
    assert not r["errors"], r["errors"]
    a_loss, d_loss = r["losses"][0], r["losses"][1]
    assert r["after_total"][ATK] == r["before_total"][ATK] - _t(a_loss), (
        "войско атакующего не сошлось с потерями движка", r)
    assert r["after_total"][DEF] == r["before_total"][DEF] - _t(d_loss), (
        "войско защитника не сошлось с потерями движка", r)
    assert len(r["returns"][DEF]) == 1, ("вылазка вернулась не один раз", r["returns"][DEF])
    if r["atk_march"] is not None:
        assert r["atk_march"]["army"], ("продолживший поход остался без рати", r["atk_march"])
        assert r["returns"][ATK] == [], ("поход продолжается, а остатки поехали домой", r)
        assert any("продолжается" in t for t in r["atk_sent"]), r["atk_sent"]
    else:
        assert len(r["returns"][ATK]) == 1, ("поход сорван, а остатки не поехали домой", r)
        assert any("провален" in t for t in r["atk_sent"]), r["atk_sent"]
    print("3. обычная встреча: исход и походы согласованы, войско на месте: OK")

    print("\nВстречный бой и чужой поход: одно разрешение на двоих.")


if __name__ == "__main__":
    asyncio.run(main())
