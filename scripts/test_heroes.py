# -*- coding: utf-8 -*-
"""Именные витязи: выдача по подвигам, привязка к походам, бафы, ранение и выкуп.

Проверяет, что:
  * витязь открывается подвигом (победы с родом) в tick.collect;
  * витязь идёт только с ратью, где его род в достаточной доле;
  * привязка к походу занимает витязя, разрешение — освобождает;
  * свипер-страховка освобождает витязя, чей поход исчез из БД;
  * ранение длится 8 часов, повторное ранение — гибель, выкуп оживляет;
  * победа с родом лечит раненого вдвое быстрее;
  * бафы атаки/обороны/лечения/груза считаются только от здоровых.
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
from game.tick import collect
from screens.common import _as_dict


async def _fresh(vk: int, name: str) -> None:
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("DELETE FROM players WHERE vk_id=?", (vk,))
        await d.execute("DELETE FROM armies WHERE vk_id=?", (vk,))
        await d.execute("DELETE FROM heroes WHERE vk_id=?", (vk,))
        await d.execute("DELETE FROM marches WHERE vk_id=?", (vk,))
        await d.execute("DELETE FROM buildings WHERE vk_id=?", (vk,))
        await d.execute("DELETE FROM garrisons WHERE owner_vk_id=?", (vk,))
        await d.commit()
    await db.create_player(vk, name, "polyane")


async def _collect(vk: int):
    p = await db.get_player(vk)
    _, ev = await collect(_as_dict(p))
    return ev


async def _check_unlock_by_deed():
    # 10 побед с пехотой → Хотен Столбовой.
    await _fresh(401, "Витязь-пехотинец")
    await db.add_win_battles(401, ["melee"] * 10)
    ev = await _collect(401)
    assert any("Хотен" in t for t in ev.get("heroes", [])), ev
    heroes = await db.get_heroes(401)
    assert any(h["code"] == "hoten" and h["state"] == "home" for h in heroes), heroes
    # Повторный тик не выдаёт дважды.
    ev2 = await _collect(401)
    assert not ev2.get("heroes"), ev2
    print("1. выдача по подвигу (10 побед с пехотой → Хотен), без дублей: OK")
    # Микула считает общие победы (players.wins), а не сумму по родам.
    await _fresh(408, "Микула")
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("UPDATE players SET wins = 30 WHERE vk_id=408")
        await d.commit()
    ev = await _collect(408)
    assert any("Микула" in t for t in ev.get("heroes", [])), ev


async def _check_hero_goes_share():
    from game.heroes import HERO_BY_CODE, hero_goes
    hoten = HERO_BY_CODE["hoten"]
    # Мелкий отряд 5 пехоты на 100 конницы — доля < 25% → витязь не идёт.
    assert not hero_goes(hoten, {"melee": 5, "cavalry": 100}), "малая доля — не идёт"
    # 30 пехоты — порог MIN_COUNT, идёт.
    assert hero_goes(hoten, {"melee": 30, "cavalry": 100})
    # Чистая пехота 10 — идёт (10 >= MIN_COUNT).
    assert hero_goes(hoten, {"melee": 10})
    # Без его рода — не идёт.
    assert not hero_goes(hoten, {"cavalry": 50})
    print("2. правило доли: мелкие рейды героя не трогают: OK")


async def _check_bind_and_release():
    await _fresh(402, "Привязка")
    await db.unlock_hero(402, "hoten")
    await db.unlock_hero(402, "vseslav")
    await db.bind_heroes(402, "march:77", ["hoten", "vseslav"])
    rows = {h["code"]: h for h in await db.get_heroes(402)}
    assert rows["hoten"]["state"] == "march:77", rows
    assert rows["hoten"]["busy_ref"] == "march:77", rows
    # Второй поход не может забрать занятого витязя.
    await db.bind_heroes(402, "march:88", ["hoten"])
    rows = {h["code"]: h for h in await db.get_heroes(402)}
    assert rows["hoten"]["state"] == "march:77", rows
    # Разрешение похода освобождает.
    freed = await db.release_heroes_by_ref(402, "march:77")
    assert sorted(freed) == ["hoten", "vseslav"], freed
    rows = {h["code"]: h for h in await db.get_heroes(402)}
    assert rows["hoten"]["state"] == "home" and rows["hoten"]["busy_ref"] is None, rows
    print("3. привязка занимает витязя, освобождение по разрешению похода: OK")


async def _check_stale_sweeper():
    await _fresh(403, "Страховка")
    await db.unlock_hero(403, "gorazd")
    await db.bind_heroes(403, "march:999", ["gorazd"])
    freed = await db.release_heroes_stale()
    assert freed == ["gorazd"], freed
    rows = {h["code"]: h for h in await db.get_heroes(403)}
    assert rows["gorazd"]["state"] == "home", rows
    print("4. свипер освобождает витязя, чей поход исчез из БД: OK")


async def _check_wound_death_ransom():
    await _fresh(404, "Ранение")
    await db.unlock_hero(404, "torvald")
    now = int(time.time())
    # Первое поражение — ранение на 8 часов.
    dead = await db.wound_heroes(404, ["torvald"])
    assert dead == [], dead
    row = await db.get_hero(404, "torvald")
    assert row["wounded_until"] and row["wounded_until"] > now + 7 * 3600, row
    # Победа лечит вдвое.
    healed = await db.heal_heroes_by_win(404, ["torvald"])
    assert healed == ["torvald"], healed
    row = await db.get_hero(404, "torvald")
    left = row["wounded_until"] - now
    assert left <= 4 * 3600 + 5, left  # ≤ половины 8 часов
    # Повторное поражение во время лечения — гибель.
    dead = await db.wound_heroes(404, ["torvald"])
    assert dead == ["torvald"], dead
    row = await db.get_hero(404, "torvald")
    assert row["dead"] == 1, row
    # Выкуп без серебра — отказ, с серебром — оживление.
    assert await db.ransom_hero(404, "torvald", 12) == "poor"
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("UPDATE players SET silver = 50 WHERE vk_id=404")
        await d.commit()
    assert await db.ransom_hero(404, "torvald", 12) == "ok"
    row = await db.get_hero(404, "torvald")
    assert row["dead"] == 0 and not row["wounded_until"] and row["state"] == "home", row
    p = await db.get_player(404)
    assert p["silver"] == 50 - 12, p["silver"]
    # Выкупленный витязь в строю: повторное нажатие серебра не берёт.
    assert await db.ransom_hero(404, "torvald", 12) == "alive"
    assert (await db.get_player(404))["silver"] == 50 - 12
    print("5. ранение 8 ч → победа лечит вдвое → повторное падение → выкуп: OK")


async def _check_bonuses_healthy_only():
    from game import heroes as hero_mod
    await _fresh(405, "Бафы")
    await db.unlock_hero(405, "hoten")     # attack +8%
    await db.unlock_hero(405, "taislava")  # heal +25% и госпиталь ×1.5
    await db.unlock_hero(405, "mikula")    # carry +15%
    heroes = await db.get_heroes(405)
    assert hero_mod.attack_mult(heroes) == {"melee": 1.08}, hero_mod.attack_mult(heroes)
    assert hero_mod.heal_mult(heroes) == 1.25 * 1.5, hero_mod.heal_mult(heroes)
    assert hero_mod.carry_mult(heroes) == 1.15, hero_mod.carry_mult(heroes)
    assert "hospital" in hero_mod.hero_flags(heroes)
    # Раненый витязь выпадает из расчёта.
    await db.wound_heroes(405, ["hoten"])
    heroes = await db.get_heroes(405)
    assert "melee" not in hero_mod.attack_mult(heroes), hero_mod.attack_mult(heroes)
    assert hero_mod.heal_mult(heroes) == 1.25 * 1.5  # Таислава здорова
    # Павший витязь тоже не работает.
    await db.wound_heroes(405, ["taislava"])
    await db.wound_heroes(405, ["taislava"])
    heroes = await db.get_heroes(405)
    assert hero_mod.heal_mult(heroes) == 1.0, hero_mod.heal_mult(heroes)
    print("6. бафы считаются только от здоровых витязей: OK")


async def _check_defense_win_counts():
    from game.resolve import _heroes_outcome_home
    await _fresh(407, "Оборона города")
    await db.unlock_hero(407, "hoten")
    # Победа в обороне (ватага отбита): победа по роду + общий счётчик побед.
    # (add_win начисляет вызывающий код — свипер набегов и PvP-бои.)
    await _heroes_outcome_home(407, {"melee": 50, "carrier": 20}, True)
    wins = await db.get_win_battles(407)
    assert wins.get("melee", 0) == 1, wins
    await db.add_win(407)  # как делает свипер набегов при отбитой ватаге
    p = await db.get_player(407)
    assert p["wins"] == 1, p["wins"]
    # Поражение в обороне: ранение, победа по роду не начисляется.
    await db.wound_heroes(407, ["hoten"])
    row = await db.get_hero(407, "hoten")
    assert row["wounded_until"], row
    await _heroes_outcome_home(407, {"melee": 50}, False)
    wins = await db.get_win_battles(407)
    assert wins.get("melee", 0) == 1, wins  # победа за поражение не даётся
    print("8. оборона города: победа даёт подвиг и wins, поражение ранит: OK")


async def _check_outcome_after_battle():
    from game.resolve import _heroes_outcome_after_battle
    await _fresh(406, "Исход боя")
    await db.unlock_hero(406, "vseslav")
    await db.bind_heroes(406, "march:5", ["vseslav"])
    # Победа с конницей в рати → победа по роду + лечение + освобождение.
    codes = await _heroes_outcome_after_battle(406, "march:5", {"cavalry": 20}, True)
    assert codes == ["vseslav"], codes
    wins = await db.get_win_battles(406)
    assert wins.get("cavalry", 0) == 1, wins
    row = await db.get_hero(406, "vseslav")
    assert row["state"] == "home", row
    # Поражение → ранение + освобождение.
    await db.bind_heroes(406, "march:6", ["vseslav"])
    codes = await _heroes_outcome_after_battle(406, "march:6", {"cavalry": 20}, False)
    assert codes == ["vseslav"], codes
    row = await db.get_hero(406, "vseslav")
    assert row["wounded_until"] and row["state"] == "home", row
    print("7. исход боя: победа — статы и лечение, поражение — ранение: OK")


async def _check_torvald_counts_strikes():
    """Подвиг Торвальда: считаются бои с ударом наёмников при любом исходе."""
    from game.heroes import HERO_BY_CODE, deed_progress
    from game.resolve import _heroes_outcome_after_battle, _heroes_outcome_home
    await _fresh(409, "Торвальд")
    # Поражение с наёмниками в обороне — тоже удар, победа не нужна.
    await _heroes_outcome_home(409, {"mercenary": 20, "melee": 50}, False)
    deeds = await db.get_hero_deeds(409)
    assert deeds.get("mercenary_strike") == 1, deeds
    # Победа без наёмников в рати — не считается.
    await _heroes_outcome_home(409, {"melee": 50}, True)
    deeds = await db.get_hero_deeds(409)
    assert deeds.get("mercenary_strike") == 1, deeds
    # Добор до 10 ударов: часть — в походах, часть — в обороне.
    for i in range(4):
        await _heroes_outcome_after_battle(409, "march:{}".format(100 + i),
                                          {"mercenary": 30}, i % 2 == 0)
    await _heroes_outcome_home(409, {"mercenary": 30}, False)
    await _heroes_outcome_home(409, {"mercenary": 30}, True)
    await _heroes_outcome_home(409, {"mercenary": 30}, True)
    await _heroes_outcome_home(409, {"mercenary": 30}, False)
    await _heroes_outcome_home(409, {"mercenary": 30}, True)
    deeds = await db.get_hero_deeds(409)
    assert deeds.get("mercenary_strike") == 10, deeds
    cfg = HERO_BY_CODE["torvald"]
    assert deed_progress(cfg, 0, {}, deeds) == cfg["deed"], deeds
    ev = await _collect(409)
    assert any("Торвальд" in t for t in ev.get("heroes", [])), ev
    rows = {h["code"]: h for h in await db.get_heroes(409)}
    assert rows["torvald"]["state"] == "home", rows
    # Чужой род удары не начисляет.
    await _fresh(410, "Без наёмников")
    await _heroes_outcome_after_battle(410, "march:200", {"melee": 40, "ranged": 20}, True)
    assert not (await db.get_hero_deeds(410)).get("mercenary_strike"), await db.get_hero_deeds(410)
    print("9. Торвальд: 10 ударов наёмников при любом исходе → витязь открыт: OK")


class _Msg:
    """Копилка ответов экрана: то, что игрок реально увидит в чате."""

    def __init__(self):
        self.answers = []
        self.keyboards = []

    async def answer(self, text, **kwargs):
        self.answers.append(text)
        self.keyboards.append(kwargs.get("keyboard"))


async def _check_ransom_answers():
    """Отказ на выкуп называет причину: имя или витязь ещё не открыт.

    Игрок из фидбэка трижды набрал «Витязь выкупить Зареслав вещий» и трижды
    получил «Нет такого витязя»: имя верное, а витязя у него ещё не было —
    ответ врал и не говорил, что делать.
    """
    from game.heroes import resolve_hero_code
    from screens.heroes import handle_hero_ransom

    # Имя с телефона: регистр, скобки, «ё», лишние пробелы, хвост падежа.
    for text in ("Зареслав вещий", "ЗАРЕСЛАВ ВЕЩИЙ", "(Зареслав Вещий)",
                 "Зареслав  Вещий", "Зареслав", "Зареслава", "вещий", "zareslav"):
        assert resolve_hero_code(text) == "zareslav", (text, resolve_hero_code(text))
    assert resolve_hero_code("го") is None, "короткий огрызок не должен открывать Горазда"
    assert resolve_hero_code("василиса") is None

    await _fresh(411, "Выкуп-ответы")
    player = _as_dict(await db.get_player(411))
    m = _Msg()
    await handle_hero_ransom(m, player, "василиса")
    out = m.answers[-1]
    assert "Не знаю витязя" in out and "Зареслав Вещий" in out, out

    # Имя верное, витязь не открыт: подвиг, прогресс и куда идти.
    m = _Msg()
    await handle_hero_ransom(m, player, "Зареслав вещий")
    out = m.answers[-1]
    assert "ещё не открыт" in out, out
    assert "10 побед с жрецами в отряде" in out, out
    assert "Выкупают только павших" in out, out

    # Открытый павший витязь выкупается по тому же набору вариантов имени.
    await db.unlock_hero(411, "zareslav")
    await db.wound_heroes(411, ["zareslav"])
    await db.wound_heroes(411, ["zareslav"])
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("UPDATE players SET silver = 50 WHERE vk_id=411")
        await d.commit()
    player = _as_dict(await db.get_player(411))
    m = _Msg()
    await handle_hero_ransom(m, player, "Зареслав Вещий)")
    assert "возвращён в строй" in m.answers[-1], m.answers[-1]
    m = _Msg()
    await handle_hero_ransom(m, player, "Зареслава")
    assert "не пал" in m.answers[-1], m.answers[-1]
    print("10. выкуп: верное имя при неоткрытом витязе не врёт «нет такого»: OK")


async def _run_all():
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_heroes.db")
    await db.init_db()
    await _check_unlock_by_deed()
    await _check_torvald_counts_strikes()
    await _check_hero_goes_share()
    await _check_bind_and_release()
    await _check_stale_sweeper()
    await _check_wound_death_ransom()
    await _check_bonuses_healthy_only()
    await _check_outcome_after_battle()
    await _check_defense_win_counts()
    await _check_ransom_answers()
    print("\nВСЕ ПРОВЕРКИ ВИТЯЗЕЙ: OK")


def test_all_heroes():
    """Точка входа для pytest: все сценарии витязей."""
    asyncio.run(_run_all())


if __name__ == "__main__":
    asyncio.run(_run_all())