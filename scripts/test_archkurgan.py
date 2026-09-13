# -*- coding: utf-8 -*-
"""Архикурган: спавн первым тиком, кнопка атаки, падение и знамя Орды.

Плюс проверка, что обычные знамёна выдаются тиком по статам игрока.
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
import main as m
from game.archkurgan import ArchkurganState
from game.sweepers import _arch_kurgan_tick


class Msg:
    def __init__(self, vk_id, text):
        self.from_id = str(vk_id)
        self.text = text
        self.answers = []

    async def answer(self, text, **kwargs):
        self.answers.append(text)


async def send(vk, text):
    msg = Msg(vk, text)
    await m.route_message(msg)
    return " ".join(msg.answers)


async def setup_player(vk, army=None):
    await db.create_player(vk, "Тест", "polyane")
    await db.set_coords(vk, 50, 50)
    if army:
        await db.set_army(vk, army)


async def set_arch_active(remaining=None, arch_power=5000, escalation=1.2, grace_offset=-3 * 86400):
    """Живой Архикурган без недели покоя (можно атаковать)."""
    now = time.time()
    state = ArchkurganState(
        spawn_time=now - 10 * 86400,
        grace_end=now + grace_offset,
        arch_power=arch_power,
        remaining_army=remaining if remaining is not None else {
            "arch_inf": 2000, "arch_rid": 1200, "arch_ber": 900,
            "arch_sha": 400, "arch_chf": 200,
        },
        escalation=escalation,
    )
    await db.set_arch_kurgan_state(state.__dict__)


def test_archkurgan_tick_spawns():
    asyncio.run(_spawns())


async def _spawns():
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_arch_spawn.db")
    await db.init_db()
    # Первый тик без состояния: Архикурган пробуждается и сохраняется.
    await _arch_kurgan_tick()
    raw = await db.get_arch_kurgan_state()
    assert raw and raw["spawn_time"], raw
    assert raw["grace_end"] > raw["spawn_time"]
    assert sum((raw.get("remaining_army") or {}).values()) > 0
    # Состояние переживает JSON-круг (set → list → set) без падений.
    await _arch_kurgan_tick()
    raw2 = await db.get_arch_kurgan_state()
    assert isinstance(raw2["hit_cities_this_wave"], set), raw2["hit_cities_this_wave"]


def test_archkurgan_attack_button_works():
    asyncio.run(_attack_button())


async def _attack_button():
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_arch_attack.db")
    await db.init_db()
    vk = 999900
    await setup_player(vk, {"melee": 500, "ranged": 200, "carrier": 100})
    await set_arch_active()
    out = await send(vk, "⚔ Атаковать Архикурган")
    assert "Штурм Архикургана" in out, out
    raw = await db.get_arch_kurgan_state()
    assert raw and raw["alive"] is True
    assert "hit_cities_this_wave" in raw
    # Войско после боя осталось целым числом (потери списаны корректно).
    army = await db.get_army(vk)
    assert sum(army.values()) >= 0


def test_archkurgan_grace_blocks_attack():
    asyncio.run(_grace_blocks())


async def _grace_blocks():
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_arch_grace.db")
    await db.init_db()
    vk = 999901
    await setup_player(vk, {"melee": 500})
    await set_arch_active(grace_offset=+3 * 86400)
    out = await send(vk, "⚔ Атаковать Архикурган")
    assert "покоя" in out, out


def test_archkurgan_attack_cooldown_blocks_second():
    asyncio.run(_cooldown_blocks())


async def _cooldown_blocks():
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_arch_cd.db")
    await db.init_db()
    vk = 999904
    await setup_player(vk, {"melee": 500})
    await set_arch_active()
    out1 = await send(vk, "⚔ Атаковать Архикурган")
    assert "Штурм Архикургана" in out1, out1
    # Второй удар сразу — заблокирован кулдауном (30 минут).
    out2 = await send(vk, "⚔ Атаковать Архикурган")
    assert "Следующий штурм через" in out2, out2
    raw = await db.get_arch_kurgan_state()
    assert str(vk) in raw["player_attack_cd"], raw["player_attack_cd"]
    # Карточка показывает остаток кулдауна и скрывает кнопку атаки.
    out3 = await send(vk, "💀 Архикурган")
    assert "Твой следующий удар через" in out3, out3
    assert "⚔ Атаковать Архикурган" not in out3


def test_archkurgan_attack_cooldown_expires():
    asyncio.run(_cooldown_expires())


async def _cooldown_expires():
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_arch_cd2.db")
    await db.init_db()
    vk = 999905
    await setup_player(vk, {"melee": 500})
    await set_arch_active()
    # Последний удар был 31 минуту назад — кулдаун истёк, атака снова доступна.
    raw = await db.get_arch_kurgan_state()
    raw["player_attack_cd"] = {str(vk): time.time() - 31 * 60}
    await db.set_arch_kurgan_state(raw)
    out = await send(vk, "⚔ Атаковать Архикурган")
    assert "Штурм Архикургана" in out, out


def test_archkurgan_leaderboard_on_card():
    asyncio.run(_leaderboard())


async def _leaderboard():
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_arch_board.db")
    await db.init_db()
    vk = 999907
    await setup_player(vk, {"melee": 500, "ranged": 200})
    await set_arch_active()
    out1 = await send(vk, "⚔ Атаковать Архикурган")
    assert "Штурм Архикургана" in out1, out1
    # Карточка показывает таблицу рекордов и личный вклад игрока.
    out2 = await send(vk, "💀 Архикурган")
    assert "Рекорды штурма" in out2, out2
    assert "Твой вклад" in out2, out2
    raw = await db.get_arch_kurgan_state()
    assert raw["player_damage"].get(str(vk), 0) > 0, raw["player_damage"]


def test_archkurgan_fall_rewards_top3():
    asyncio.run(_fall_rewards())


async def _fall_rewards():
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_arch_rewards.db")
    await db.init_db()
    va, vb = 999908, 999909
    await setup_player(va, {"melee": 600, "ranged": 300})
    await setup_player(vb, {"melee": 8000, "ranged": 4000, "carrier": 500})
    await set_arch_active(remaining={"arch_inf": 3000, "arch_rid": 1500, "arch_ber": 900,
                                     "arch_sha": 400, "arch_chf": 200},
                          arch_power=5000, escalation=1.0)
    silver_a = (await db.get_player(va))["silver"]
    out_a = await send(va, "⚔ Атаковать Архикурган")
    assert "Штурм Архикургана" in out_a, out_a
    raw = await db.get_arch_kurgan_state()
    assert raw["alive"] is True  # А лишь ранил орду
    # Орда на последнем издыхании: добивающий удар убивает её целиком.
    raw["remaining_army"] = {"arch_inf": 1}
    await db.set_arch_kurgan_state(raw)
    # Второй игрок добивает орду — топ-3 получают серебро и артефакт.
    out_b = await send(vb, "⚔ Атаковать Архикурган")
    assert "ПАЛ" in out_b, out_b
    assert "Награды за урон орде" in out_b, out_b
    silver_after = (await db.get_player(va))["silver"]
    assert silver_after > silver_a, (silver_a, silver_after)
    arts = await db.get_artefacts(va)
    assert arts, arts
    raw2 = await db.get_arch_kurgan_state()
    assert raw2["player_damage"].get(str(va), 0) > 0, raw2["player_damage"]
    assert raw2["player_damage"].get(str(vb), 0) > 0, raw2["player_damage"]
    # Победитель вне боя получает уведомление о награде.
    notifs = await db.get_notifications(va)
    assert any("Архикурган ПАЛ" in n["text"] for n in notifs), notifs


def test_archkurgan_rally_hits_horde():
    asyncio.run(_rally_hits())


async def _rally_hits():
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_arch_rally.db")
    await db.init_db()
    va, vb = 999910, 999911
    for vk, name in ((va, "Глава"), (vb, "Дружинник")):
        await setup_player(vk, {"melee": 800, "ranged": 300})
    await send(va, "братчина создать Дружина")
    await send(va, "братчина пригласить {}".format(vb))
    await send(vb, "братчина принять приглашение")
    clan = await db.get_member_clan(va)
    assert clan
    await set_arch_active()
    # Глава объявляет сбор, дружинник вступает.
    out = await send(va, "сбор архикурган")
    assert "Сбор против Архикургана" in out, out
    r1 = await db.get_arch_rally(clan["id"])
    assert r1 is not None and len(r1["contributions"]) == 1
    assert await db.get_army(va) == {}, "войско главы ушло в сбор"
    out2 = await send(vb, "сбор в бой")
    assert "Всего: 2200 воинов" in out2, out2
    r2 = await db.get_arch_rally(clan["id"])
    assert len(r2["contributions"]) == 2
    # Дружина дошла до Архикургана — общий удар.
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("UPDATE arch_rallies SET arrive_at = ? WHERE clan_id = ?",
                        (int(time.time()) - 1, clan["id"]))
        await d.commit()
    due = await db.pop_due_arch_rallies(int(time.time()))
    assert len(due) == 1
    from game.sweepers import _resolve_arch_rally
    await _resolve_arch_rally(due[0])
    raw = await db.get_arch_kurgan_state()
    # Вклад в урон орде засчитан обоим участникам + кулдаун общего удара.
    assert raw["player_damage"].get(str(va), 0) > 0, raw["player_damage"]
    assert raw["player_damage"].get(str(vb), 0) > 0, raw["player_damage"]
    assert raw["player_attack_cd"].get(str(va)), raw["player_attack_cd"]
    assert raw["player_attack_cd"].get(str(vb)), raw["player_attack_cd"]
    # Орда понесла потери, но не пала.
    assert raw["alive"] is True


def test_archkurgan_rally_slays_and_rewards():
    asyncio.run(_rally_slays())


async def _rally_slays():
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_arch_rally2.db")
    await db.init_db()
    va, vb = 999912, 999913
    for vk, name in ((va, "Глава"), (vb, "Дружинник")):
        await setup_player(vk, {"melee": 6000, "ranged": 2000})
    await send(va, "братчина создать Дружина")
    await send(va, "братчина пригласить {}".format(vb))
    await send(vb, "братчина принять приглашение")
    clan = await db.get_member_clan(va)
    await set_arch_active()
    await send(va, "сбор архикурган")
    await send(vb, "сбор в бой")
    # Орда при смерти; у обоих уже есть вклад в урон с прошлых штурмов.
    raw = await db.get_arch_kurgan_state()
    raw["remaining_army"] = {"arch_inf": 1}
    raw["player_damage"] = {str(va): 3000, str(vb): 2000}
    await db.set_arch_kurgan_state(raw)
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("UPDATE arch_rallies SET arrive_at = ? WHERE clan_id = ?",
                        (int(time.time()) - 1, clan["id"]))
        await d.commit()
    due = await db.pop_due_arch_rallies(int(time.time()))
    from game.sweepers import _resolve_arch_rally
    await _resolve_arch_rally(due[0])
    st = await db.get_arch_kurgan_state()
    assert st["alive"] is False
    # Знамя Орды — инициатору сбора, топ-3 по урону — серебро и артефакт.
    assert "ordy" in await db.get_banners(va), await db.get_banners(va)
    assert await db.get_artefacts(va), await db.get_artefacts(va)
    assert await db.get_artefacts(vb), await db.get_artefacts(vb)
    notifs = await db.get_notifications(va)
    assert any("Архикурган ПАЛ" in n["text"] for n in notifs), notifs


def test_archkurgan_slain_grants_ordy_banner():
    asyncio.run(_slain())


async def _slain():
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_arch_slain.db")
    await db.init_db()
    vk = 999902
    # Огромная рать против почти пустой орды — орда истреблена с одного удара.
    await setup_player(vk, {"melee": 5000, "ranged": 3000, "carrier": 500})
    await set_arch_active(remaining={"arch_inf": 1}, arch_power=5000, escalation=1.0)
    out = await send(vk, "⚔ Атаковать Архикурган")
    assert "ПАЛ" in out, out
    assert "Знамя Орды" in out, out
    banners = await db.get_banners(vk)
    assert "ordy" in banners, banners
    raw = await db.get_arch_kurgan_state()
    assert raw["alive"] is False
    assert raw["fallen_time"], raw


def test_horde_scales_with_server_power():
    asyncio.run(_horde_scales())


async def _horde_scales():
    """Мощь орды при спавне = 40% суммарной атаки сервера, размер — от мощи."""
    import json as _json
    from game.archkurgan import (
        compute_arch_power, horde_size_for_power,
    )
    from game.estates import attack_power
    from game.sweepers import compute_server_arch_power

    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_arch_scale.db")
    await db.init_db()
    # Два игрока с армиями.
    await setup_player(999910, {"melee": 400})
    await setup_player(999911, {"melee": 100})
    a1, a2 = await db.get_army(999910), await db.get_army(999911)
    expected = compute_arch_power(int(attack_power(a1) + attack_power(a2)))
    got = await compute_server_arch_power()
    assert got == expected, (got, expected)
    # Размер орды: от мощи (мощь // 5, минимум 2000).
    assert horde_size_for_power(expected) >= 2000
    assert horde_size_for_power(expected) == max(2000, expected // 5)
    # Гарнизоны владений тоже входят в общую мощь сервера.
    await db.add_garrison(999910, 30, 30, {"melee": 50})
    expected += int(attack_power({"melee": 50}))
    expected = compute_arch_power(int(attack_power(a1) + attack_power(a2) + attack_power({"melee": 50})))
    got2 = await compute_server_arch_power()
    assert got2 == expected, (got2, expected)
    # И войска в походах — тоже.
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute(
            "INSERT INTO marches (vk_id, x, y, army_json, ready_at, kind) VALUES (?, ?, ?, ?, ?, ?)",
            (999911, 31, 31, _json.dumps({"ranged": 20}), 0, "estate_capture"),
        )
        await d.commit()
    expected = compute_arch_power(int(
        attack_power(a1) + attack_power(a2)
        + attack_power({"melee": 50}) + attack_power({"ranged": 20})))
    got3 = await compute_server_arch_power()
    assert got3 == expected, (got3, expected)


def test_horde_power_falls_with_losses():
    asyncio.run(_horde_weakens())


async def _horde_weakens():
    """Издыхающая орда слабее целой: мощь и потери падают вместе с ратью."""
    from game.archkurgan import (
        ArchkurganState, generate_army_from_proportions, horde_power,
        horde_size_for_power, resolve_archkurgan_battle,
    )
    from game.estates import attack_power

    state = ArchkurganState(arch_power=5000, escalation=1.0)
    full = generate_army_from_proportions(horde_size_for_power(state.arch_power))
    state.remaining_army = full
    power_full = horde_power(state)
    assert power_full == 5000, power_full
    state.remaining_army = generate_army_from_proportions(
        max(1, horde_size_for_power(state.arch_power) // 100))
    power_weak = horde_power(state)
    assert power_weak <= power_full // 50, (power_full, power_weak)
    # Пустая орда — нулевая мощь, а не полная; неизвестный остаток — полная.
    state.remaining_army = {}
    assert horde_power(state) == 0
    state.remaining_army = None
    assert horde_power(state) == 5000

    # Бой: добивание остатка стоит куда меньше, чем разгром целой орды.
    army = {"melee": 1200, "ranged": 400, "carrier": 200}
    power = attack_power(army)
    state.remaining_army = full
    hard = resolve_archkurgan_battle(state, dict(army), power)
    state.remaining_army = generate_army_from_proportions(
        max(1, horde_size_for_power(state.arch_power) // 100))
    easy = resolve_archkurgan_battle(state, dict(army), power)
    assert easy["power_d"] == horde_power(state), (easy["power_d"], horde_power(state))
    assert easy["power_d"] < hard["power_d"], (hard["power_d"], easy["power_d"])
    assert sum(easy["losses_a"].values()) < sum(hard["losses_a"].values()), (hard, easy)


def test_banner_granted_by_tick():
    asyncio.run(_tick_banner())


async def _tick_banner():
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_arch_banner.db")
    await db.init_db()
    vk = 999903
    await setup_player(vk, {"melee": 100})
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("UPDATE players SET wins = 1 WHERE vk_id = ?", (vk,))
        await d.commit()
    from screens.common import _as_dict
    from game.tick import collect
    player = await db.get_player(vk)
    _, ev = await collect(_as_dict(player))
    assert "pervaya" in await db.get_banners(vk), ev
    assert "Первый стяг" in ev.get("banners", []), ev