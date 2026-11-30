# -*- coding: utf-8 -*-
"""Архикурган: спавн первым тиком, кнопка атаки, падение и знамя Орды.

Плюс проверка, что обычные знамёна выдаются тиком по статам игрока.

Файл запускается как скрипт: без блока `main()` внизу раннер выполнял бы
только определения функций, и все проверки молча «проходили» бы сами собой.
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
from screens.common import fmt_wait
from screens.map import _archkurgan_loss_lines, _archkurgan_return_message


class Msg:
    def __init__(self, vk_id, text):
        self.from_id = str(vk_id)
        self.text = text
        self.answers = []
        # Клавиатуры ответов: по ним видно, какие кнопки бот повесил на экран.
        self.keyboards = []

    async def answer(self, text, **kwargs):
        self.answers.append(text)
        self.keyboards.append(kwargs.get("keyboard"))


async def send(vk, text):
    msg = Msg(vk, text)
    await m.route_message(msg)
    return " ".join(msg.answers)


async def send_with_buttons(vk, text):
    """Ответ вместе с подписями кнопок последнего экрана."""
    msg = Msg(vk, text)
    await m.route_message(msg)
    kb = msg.keyboards[-1] if msg.keyboards else None
    if isinstance(kb, str):
        import json
        try:
            kb = json.loads(kb)
        except ValueError:
            kb = {}
    labels = [btn.get("action", {}).get("label", "")
              for row in (kb or {}).get("buttons", []) for btn in row]
    return " ".join(msg.answers), labels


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
    # Состояние переживает JSON-круг без падений, а запись старого образца
    # (с полями снятых волн) читается без ошибок — их отсекает state_from_raw.
    await _arch_kurgan_tick()
    raw2 = await db.get_arch_kurgan_state()
    assert isinstance(raw2["pool"], dict), raw2["pool"]
    assert raw2["last_pool_update"] >= raw["spawn_time"], raw2["last_pool_update"]
    from game.archkurgan import state_from_raw
    legacy = state_from_raw(dict(raw2, hit_cities_this_wave=["2026-10-02-9"],
                                 last_attack_cycle=1.0))
    assert legacy.alive is True and legacy.pool == raw2["pool"]


def test_archkurgan_attack_button_works():
    asyncio.run(_attack_button())


async def _attack_button():
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_arch_attack.db")
    await db.init_db()
    vk = 999900
    await setup_player(vk, {"melee": 500, "ranged": 200, "carrier": 100})
    await set_arch_active()
    horde_before = sum((await db.get_arch_kurgan_state())["remaining_army"].values())
    out = await send(vk, "⚔ Атаковать Архикурган")
    # Кнопка лишь выводит рать походом: бой идёт по приходе к орде.
    assert "Рать выступила к Архикургану" in out, out
    assert await db.get_army(vk) == {}, "войско ушло из города"
    marches = await db.get_marches(vk)
    assert len(marches) == 1 and marches[0]["kind"] == "arch_attack", marches
    # Поход виден в «Походах» — его можно перехватить, как любую чужую рать.
    from game.scouting import VISIBLE_KINDS
    assert "arch_attack" in VISIBLE_KINDS
    raw = await db.get_arch_kurgan_state()
    assert sum((raw.get("remaining_army") or {}).values()) == horde_before, "орда ещё не тронута"
    # Карточка говорит о рати в пути и прячет кнопку, покуда она не дошла.
    card = await send(vk, "💀 Архикурган")
    assert "Рать идёт на штурм" in card, card
    assert "⚔ Атаковать Архикурган" not in card, card
    # Карта и «Армия» знают о походе: под картой — строка со сроком, а в
    # «Армии» — место, куда рать идёт, и когда придёт.
    road = await send(vk, "карта 50 50")
    assert "🚩 Штурм Архикургана (100, 100)" in road, road
    assert "придёт через" in road, road
    army_screen = await send(vk, "армия")
    assert "🚩 Рати в пути:" in army_screen, army_screen
    assert "Штурм Архикургана (100, 100) — придёт через " in army_screen, army_screen
    # Полпути: рать видна на клетке хода, а не только у города.
    async with aiosqlite.connect(db.DB_PATH) as conn:
        half = int(time.time())
        await conn.execute(
            "UPDATE marches SET created_at = ?, ready_at = ? WHERE vk_id = ?",
            (half - 1800, half + 1800, vk))
        await conn.commit()
    from game.worldmap import MARCH_MARK
    mid = await send(vk, "карта 75 75")
    assert MARCH_MARK in mid and "рать у (75, 75)" in mid, mid
    # Рать дошла до (100;100) — штурм.
    from game.sweepers import _process_march
    for m in await db.finish_marches_due(int(time.time()) + 10 ** 9):
        await _process_march(m)
    joined = " ".join(n["text"] for n in await db.get_notifications(vk))
    assert "Штурм Архикургана" in joined, joined
    raw = await db.get_arch_kurgan_state()
    assert raw and raw["alive"] is True
    assert "pool" in raw
    # Уцелевшие идут домой обратным маршем, а не появляются в городе.
    road_home = [m for m in await db.get_marches(vk) if m["kind"] == "return"]
    assert road_home, await db.get_marches(vk)
    assert sum(sum(m["army"].values()) for m in road_home) > 0, road_home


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
    assert "Рать выступила" in out1, out1
    # Рать дошла и ударила: срок отдыха ставит бой, а не выступление.
    from game.sweepers import _process_march
    for m in await db.finish_marches_due(int(time.time()) + 10 ** 9):
        await _process_march(m)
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
    # Последний удар был 31 минуту назад — кулдаун истёк, штурм снова доступен.
    raw = await db.get_arch_kurgan_state()
    raw["player_attack_cd"] = {str(vk): time.time() - 31 * 60}
    await db.set_arch_kurgan_state(raw)
    out = await send(vk, "⚔ Атаковать Архикурган")
    assert "Рать выступила" in out, out
    from game.sweepers import _process_march
    for m in await db.finish_marches_due(int(time.time()) + 10 ** 9):
        await _process_march(m)
    raw = await db.get_arch_kurgan_state()
    assert str(vk) in (raw.get("player_damage") or {}), raw.get("player_damage")


def test_archkurgan_leaderboard_on_card():
    asyncio.run(_leaderboard())


async def _leaderboard():
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_arch_board.db")
    await db.init_db()
    vk = 999907
    await setup_player(vk, {"melee": 500, "ranged": 200})
    await set_arch_active()
    # Сокровищница уже не пуста: карточка должна говорить о ней сама.
    raw0 = await db.get_arch_kurgan_state()
    raw0["pool"] = {"grain": 1234, "gold": 77}
    await db.set_arch_kurgan_state(raw0)
    out1 = await send(vk, "⚔ Атаковать Архикурган")
    assert "Рать выступила" in out1, out1
    from game.sweepers import _process_march
    for m in await db.finish_marches_due(int(time.time()) + 10 ** 9):
        await _process_march(m)
    # Карточка показывает таблицу рекордов и личный вклад игрока.
    out2 = await send(vk, "💀 Архикурган")
    assert "Рекорды штурма" in out2, out2
    assert "Твой вклад" in out2, out2
    assert "Сокровищница орды: Еда 1234" in out2, out2
    # Снятые строки про атаки орды и пояснение о добыче в карточку не вернулись.
    assert "Атаки" not in out2 and "достанутся победителям" not in out2, out2
    raw = await db.get_arch_kurgan_state()
    assert raw["player_damage"].get(str(vk), 0) > 0, raw["player_damage"]


def test_archkurgan_card_shows_horde_roster():
    """Карточка называет, из кого состоит орда, — в бою и в неделю покоя.

    Раньше карточка говорила только общее число воинов, и усилить свою рать
    под орду было не по чему. Готовятся в неделю покоя — значит, и там тот же
    перечень, а не только в день боя.
    """
    asyncio.run(_card_roster())


async def _card_roster():
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_arch_roster.db")
    await db.init_db()
    vk = 999920
    await setup_player(vk, {"melee": 500})
    await set_arch_active(remaining={"arch_inf": 3000, "arch_rid": 1500,
                                     "arch_ber": 900, "arch_sha": 40})
    out = await send(vk, "💀 Архикурган")
    assert "Армия орды: 5440 воинов" in out, out
    assert "Дикари-пехотинцы: 3000" in out, out
    assert "Дикари-пращники: 1500" in out, out
    assert "Дикари-берсерки: 900" in out, out
    assert "Дикари-шаманы: 40" in out, out
    # Выбитый род в перечне не называется.
    assert "Дикари-вожди" not in out, out
    # Порядок постоянный: пехота первой, шаманы последними.
    assert (out.index("Дикари-пехотинцы") < out.index("Дикари-пращники")
            < out.index("Дикари-берсерки") < out.index("Дикари-шаманы")), out

    # Неделя покоя показывает тот же состав: по нему и готовятся к штурму.
    await set_arch_active(grace_offset=+3 * 86400)
    out2 = await send(vk, "💀 Архикурган")
    assert "покоя" in out2, out2
    assert "Армия орды: 4700 воинов" in out2, out2
    assert "Дикари-пехотинцы: 2000" in out2, out2
    assert "Дикари-вожди: 200" in out2, out2
    print("  состав орды виден в карточке и в покое — OK")


def test_archkurgan_card_numbers_match_battle():
    """Карточка и отчёт о бое говорят одни и те же числа.

    Было два расхождения: «мощь» орды без множителя толпы (92979) против
    «орда» в отчёте (79032), и «Твоя сила» без наук, реликвий и знамён — рать
    на карточке была слабее той, что реально приходит на штурм. Теперь оба
    числа боевые, и второе считается тем же `arch_attack_power`.
    """
    asyncio.run(_card_numbers())


async def _card_numbers():
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_arch_numbers.db")
    await db.init_db()
    vk = 999921
    await setup_player(vk, {"melee": 800, "ranged": 300})
    await set_arch_active()
    # Всё, что идёт в бой и чего карточка раньше не видела.
    await db.learn_science(vk, "ratnoe")             # атака +10%
    await db.add_artefact(vk, "mech_askolda", 1)     # атака +3%
    await db.grant_banner(vk, "pervaya")             # атака +3%
    async with aiosqlite.connect(db.DB_PATH) as conn:
        await conn.execute(
            "UPDATE buildings SET level = 5 WHERE vk_id = ? AND code = 'dvor_volkhvov'",
            (vk,))
        await conn.commit()

    from game.archkurgan import (arch_attack_power, horde_battle_power,
                                 resolve_archkurgan_battle, state_from_raw)
    from game.artefacts import artefact_bonuses
    from game.banners import banner_effects
    from game.buildings import volkhvy_buffs
    from game.estates import attack_power

    army = await db.get_army(vk)
    learned = await db.get_sciences(vk)
    levels = await db.get_levels(vk)
    arts = artefact_bonuses(await db.get_artefacts(vk))
    banners = banner_effects(await db.get_banners(vk))
    vol = volkhvy_buffs(levels.get("dvor_volkhvov", {}).get("level", 0))
    expect_my = arch_attack_power(army, learned, artefact_attack=arts["attack"],
                                  banner_attack=banners["attack"], vol=vol)
    assert expect_my > attack_power(army), (expect_my, attack_power(army))

    out = await send(vk, "💀 Архикурган")
    state = state_from_raw(await db.get_arch_kurgan_state())
    assert "сила: {}".format(horde_battle_power(state)) in out, out
    assert "Твоя сила: {}".format(expect_my) in out, out
    # «Мощи» без строя в карточке больше нет: два числа об одном войске
    # заставляли игрока гадать, какое из них настоящее.
    assert "мощь" not in out, out

    # Те же числа идут в бой: отчёт берёт их теми же функциями.
    report = resolve_archkurgan_battle(state, dict(army), expect_my)
    assert report["power_d"] == horde_battle_power(state), \
        (report["power_d"], horde_battle_power(state))
    assert report["power_a"] == expect_my, (report["power_a"], expect_my)
    print("  карточка и отчёт боя называют одни и те же числа — OK")


def test_archkurgan_rally_card_shows_power():
    """Сила сбора на карточке — та же, чем дружина бьёт.

    В сборе был только счёт воинов: сравнить дружину с силой орды было не по
    чему, а науки участников, реликвии, знамя и Двор волхвов инициатора в её
    силу никто не сводил. Теперь карточка считает тем же `arch_attack_power`,
    что и бой сбора, и число совпадает с «Нашими силами» в отчёте.
    """
    asyncio.run(_rally_card_power())


async def _rally_card_power():
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_arch_rally_pow.db")
    await db.init_db()
    va, vb = 999922, 999923
    # Рати разного состава: в перечне видно, чья строка какая.
    await setup_player(va, {"melee": 800, "ranged": 300})
    await setup_player(vb, {"melee": 500})
    await send(va, "братчина создать Дружина")
    await send(va, "братчина пригласить {}".format(vb))
    await send(vb, "братчина принять приглашение")
    clan = await db.get_member_clan(va)
    await set_arch_active()
    # Глава даёт сбору науку, реликвию, знамя и Двор волхвов, дружинник — свою
    # науку: без наук всех участников число на карточке было бы меньше боевого.
    await db.learn_science(va, "ratnoe")
    await db.learn_science(vb, "voinstvo")
    await db.add_artefact(va, "mech_askolda", 1)
    await db.grant_banner(va, "pervaya")
    async with aiosqlite.connect(db.DB_PATH) as conn:
        await conn.execute(
            "UPDATE buildings SET level = 5 WHERE vk_id = ? AND code = 'dvor_volkhvov'",
            (va,))
        await conn.commit()
    await send(va, "сбор архикурган")
    await send(vb, "сбор в бой")

    from game.archkurgan import arch_attack_power, rally_army
    from game.artefacts import artefact_bonuses
    from game.banners import banner_effects
    from game.buildings import volkhvy_buffs

    rally = await db.get_arch_rally(clan["id"])
    marching = await db.get_rally_marches(clan["id"], "arch_rally")
    init = int(rally["initiator"])
    arts = artefact_bonuses(await db.get_artefacts(init))
    banners = banner_effects(await db.get_banners(init))
    vol = volkhvy_buffs((await db.get_levels(init)).get("dvor_volkhvov", {}).get("level", 0))
    combined = rally_army([m["army"] for m in marching])
    learned = set()
    for vk in (va, vb):
        learned |= await db.get_sciences(vk)
    expect = arch_attack_power(combined, learned, artefact_attack=arts["attack"],
                               banner_attack=banners["attack"], vol=vol)
    only_init = arch_attack_power(combined, await db.get_sciences(va),
                                  artefact_attack=arts["attack"],
                                  banner_attack=banners["attack"], vol=vol)
    assert expect > only_init, (expect, only_init)

    out = await send(va, "💀 Архикурган")
    assert "Сбор братчины: 1600 воинов" in out, out
    assert "   сила: {}".format(expect) in out, out
    # Вклад каждого — по общей прибавке дружины: имена, сила и воины видны,
    # а числа в сумме дают силу сбора (расхождение только от округления).
    parts = {int(m["vk_id"]): arch_attack_power(
        m["army"], learned, artefact_attack=arts["attack"],
        banner_attack=banners["attack"], vol=vol) for m in marching}
    # Вожак помечен, и видно, чьи прибавки идут всей дружине.
    assert "   • Тест (вожак) — сила {}, 1100 воинов, в пути".format(parts[va]) in out, out
    assert "   • Тест — сила {}, 500 воинов, в пути".format(parts[vb]) in out, out
    assert ("   вожак сбора Тест — его знамя, реликвия и Двор волхвов крепят всю дружину"
            in out), out
    assert abs(sum(parts.values()) - expect) <= 2, (parts, expect)

    # Дружина дошла и ударила: в отчёте то же число, что стояло на карточке.
    from game.sweepers import _process_march, _resolve_arch_rally
    for march in await db.finish_marches_due(int(time.time()) + 10 ** 9):
        await _process_march(march)
    # Пришедшие рати в списке уже без пометки «в пути».
    arrived = await send(va, "💀 Архикурган")
    assert "в пути" not in arrived, arrived
    assert "   • Тест (вожак) — сила {}, 1100 воинов\n".format(parts[va]) in arrived, arrived
    assert "   • Тест — сила {}, 500 воинов\n".format(parts[vb]) in arrived, arrived
    async with aiosqlite.connect(db.DB_PATH) as conn:
        await conn.execute("UPDATE arch_rallies SET arrive_at = ? WHERE clan_id = ?",
                           (int(time.time()) - 1, clan["id"]))
        await conn.commit()
    due = await db.pop_due_arch_rallies(int(time.time()))
    await _resolve_arch_rally(due[0])
    joined = " ".join(n["text"] for n in await db.get_notifications(va))
    assert "Наши силы: {} · орда:".format(expect) in joined, joined
    print("  сила сбора на карточке совпадает с боем — OK")


def test_archkurgan_rally_card_counts_down():
    """Карточка называет срок выступления и приход каждой рати в пути.

    Срок продлевается ради опоздавшей рати (`set_arch_rally_arrive_at` с
    `only_extend`): после её вступления карточка должна показывать уже новое
    время, а не прежнее. Срок встаёт на две минуты позже прихода рати — тот
    же запас, что и при объявлении сбора: удар не идёт в миг её входа в
    дружину. И остаток срока — целыми секундами: с дробным `now` там стояло
    «19.30000000000001 с».
    """
    asyncio.run(_rally_card_countdown())


async def _rally_card_countdown():
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_arch_rally_count.db")
    await db.init_db()
    va, vb = 999930, 999931
    # Вожак у самой орды, дружинник подальше: его рать и продлит сбор.
    await setup_player(va, {"melee": 300})
    await setup_player(vb, {"melee": 400})
    await db.set_coords(va, 97, 97)
    await db.set_coords(vb, 85, 85)
    await send(va, "братчина создать Дружина")
    await send(va, "братчина пригласить {}".format(vb))
    await send(vb, "братчина принять приглашение")
    clan = await db.get_member_clan(va)
    await set_arch_active()
    await send(va, "сбор архикурган")

    from screens.common import fmt_duration

    def countdown(card):
        """Строка «⏳ выступление через …» как её видит игрок."""
        tag = "   ⏳ выступление через "
        assert tag in card, card
        return card[card.index(tag) + len(tag):].split("\n", 1)[0]

    def expected(at):
        """Срок карточки — с запасом в секунду на ход часов между вызовами."""
        left = int(at) - int(time.time())
        return (fmt_duration(left), fmt_duration(left + 1))

    first = await db.get_arch_rally(clan["id"])
    card = await send(va, "💀 Архикурган")
    left_first = countdown(card)
    assert left_first in expected(first["arrive_at"]), (left_first, first["arrive_at"])
    assert "." not in left_first, left_first
    # Отсчёт стоит выше перечня участников, а не в его хвосте.
    assert card.index("⏳ выступление через ") < card.index("   • Тест"), card
    # Рать вожака ещё идёт — у неё свой срок прихода.
    assert ", в пути, придёт через " in card, card

    # Вступил дальний дружинник: рать идёт дольше, срок сбора продлён.
    await send(vb, "сбор в бой")
    rally = await db.get_arch_rally(clan["id"])
    assert int(rally["arrive_at"]) > int(first["arrive_at"]), (rally, first)
    last = max(int(m["ready_at"]) for m in
                await db.get_rally_marches(clan["id"], "arch_rally"))
    assert int(rally["arrive_at"]) - last == 120, (rally["arrive_at"], last)

    card = await send(va, "💀 Архикурган")
    left_new = countdown(card)
    assert left_new in expected(rally["arrive_at"]), (left_new, rally["arrive_at"])
    assert left_new != left_first, (left_new, left_first)
    # Обе рати в пути, и у каждой назван срок прихода.
    assert card.count(", в пути, придёт через ") == 2, card
    # О продлении сказано и в вести участникам — с новым временем.
    news = " ".join(n["text"] for n in await db.get_notifications(va))
    assert "Сбор ждёт эту рать: выступление через " in news, news
    assert "выступил к Архикургану" in news, news
    print("  карточка считает срок выступления и приход ратей — OK")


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
    assert "Рать выступила" in out_a, out_a
    from game.sweepers import _process_march
    for m in await db.finish_marches_due(int(time.time()) + 10 ** 9):
        await _process_march(m)
    raw = await db.get_arch_kurgan_state()
    assert raw["alive"] is True  # А лишь ранил орду
    # Орда на последнем издыхании: добивающий удар убивает её целиком.
    raw["remaining_army"] = {"arch_inf": 1}
    await db.set_arch_kurgan_state(raw)
    # Второй игрок добивает орду — топ-3 получают серебро и артефакт.
    out_b = await send(vb, "⚔ Атаковать Архикурган")
    assert "Рать выступила" in out_b, out_b
    for m in await db.finish_marches_due(int(time.time()) + 10 ** 9):
        await _process_march(m)
    joined = " ".join(n["text"] for n in await db.get_notifications(vb))
    assert "ПАЛ" in joined, joined
    assert "Награды за урон орде" in joined, joined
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


def test_archkurgan_army_selection():
    asyncio.run(_army_selection())


async def _army_selection():
    """Состав рати на штурм выбирается: ушла часть войска, остальное — дома."""
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_arch_select.db")
    await db.init_db()
    vk = 999913
    await setup_player(vk, {"melee": 400, "ranged": 120, "carrier": 30})
    await set_arch_active()
    # Карточка предлагает и всю рать, и подбор состава.
    _card, buttons = await send_with_buttons(vk, "💀 Архикурган")
    assert "⚔ Атаковать Архикурган" in buttons, buttons
    assert "⚔ Выбрать войско" in buttons, buttons
    # Кнопка подбора открывает экран состава — и сама рать не трогается.
    compose, compose_buttons = await send_with_buttons(vk, "⚔ Выбрать войско")
    assert "выбери состав" in compose, compose
    assert "Формат: «штурм пехота 10" in compose, compose
    assert "⚔ Вся армия: архикурган" in compose_buttons, compose_buttons
    assert await db.get_army(vk) == {"melee": 400, "ranged": 120, "carrier": 30}
    # Состав текстом: уходит только то, что назвали.
    out = await send(vk, "штурм пехота 150")
    assert "Рать выступила к Архикургану" in out, out
    assert "В городе осталось" in out and "Конница" not in out, out
    home = await db.get_army(vk)
    assert home == {"melee": 250, "ranged": 120, "carrier": 30}, home
    marches = await db.get_marches(vk)
    assert [m["kind"] for m in marches] == ["arch_attack"], marches
    assert marches[0]["army"] == {"melee": 150}, marches[0]["army"]
    print("  состав рати на штурм выбирается, остальное остаётся в городе — OK")


def test_archkurgan_loot_travels_home():
    asyncio.run(_loot_home())


async def _loot_home():
    """Добыча за штурм едет домой на обозе, как из чужого города."""
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_arch_loot.db")
    await db.init_db()
    vk = 999914
    await setup_player(vk, {"melee": 3000, "ranged": 1200})
    await send(vk, "братчина создать Дружина")
    clan = await db.get_member_clan(vk)
    assert clan is not None
    await set_arch_active(remaining={"arch_inf": 4000, "arch_rid": 2000,
                                     "arch_ber": 1500, "arch_sha": 600,
                                     "arch_chf": 300})
    gold_before = (await db.get_player(vk))["gold"]
    res_before = {r: (await db.get_player(vk))[r] for r in ("grain", "wood", "iron")}
    out = await send(vk, "⚔ Атаковать Архикурган")
    assert "Рать выступила" in out, out
    from game.sweepers import _process_march
    for m in await db.finish_marches_due(int(time.time()) + 10 ** 9):
        await _process_march(m)
    joined = " ".join(n["text"] for n in await db.get_notifications(vk))
    # В вести — обоз, а не готовый склад.
    assert "Обоз везёт добычу" in joined and "сдаст по возвращении рати" in joined, joined
    # Орда платит не только золотом: в обозе еда, дерево и железо
    # (в карточке рода зовутся со строчной — «• еда +1200»).
    from screens.common import RES_TITLES
    for res in ("grain", "wood", "iron"):
        assert "{} +".format(RES_TITLES[res]).lower() in joined.lower(), (res, joined)
    # Орда жива — остаток назван.
    assert "👹 Орды осталось:" in joined, joined
    assert "Добыча сдана на склад" not in joined, joined
    assert "Десятина" not in joined, joined
    # Пока рать в дороге, склад и казна братчины не тронуты.
    assert (await db.get_player(vk))["gold"] == gold_before, "добыча упала на склад сразу"
    treas_before = (await db.get_clan(clan["id"]))["gold"]
    back = [m for m in await db.get_marches(vk) if m["kind"] == "return"]
    assert back and back[0]["loot"], back
    for m in await db.finish_marches_due(int(time.time()) + 10 ** 9):
        await _process_march(m)
    gold_after = (await db.get_player(vk))["gold"]
    assert gold_after > gold_before, (gold_before, gold_after)
    for res, was in res_before.items():
        now = (await db.get_player(vk))[res]
        assert now > was, (res, was, now)
    treas_after = (await db.get_clan(clan["id"]))["gold"]
    assert treas_after > treas_before, (treas_before, treas_after)
    home = " ".join(n["text"] for n in await db.get_notifications(vk))
    assert "Обоз сдал на склад" in home, home
    assert "В казну братчины" in home, home
    print("  добыча и десятина приезжают домой с обозом, а не падают сразу — OK")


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
    # Глава объявляет сбор, дружинник вступает: оба идут к орде маршем.
    out = await send(va, "сбор архикурган")
    assert "Сбор против Архикургана" in out, out
    r1 = await db.get_arch_rally(clan["id"])
    assert r1 is not None and r1["contributions"] == [], "в дружину раньше времени никто не входит"
    assert await db.get_army(va) == {}, "войско главы ушло в поход"
    marching = await db.get_rally_marches(clan["id"], "arch_rally")
    assert len(marching) == 1 and marching[0]["army"].get("melee") == 800, marching
    out2 = await send(vb, "сбор в бой")
    assert "Всего: 2200 воинов" in out2, out2
    assert len(await db.get_rally_marches(clan["id"], "arch_rally")) == 2
    # Рати дошли до (100;100) — входят в дружину.
    from game.sweepers import _process_march
    for march in await db.finish_marches_due(int(time.time()) + 10 ** 9):
        await _process_march(march)
    r2 = await db.get_arch_rally(clan["id"])
    assert len(r2["contributions"]) == 2, r2["contributions"]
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
    # Орда понесла потери, но не пала — и отчёт называет её остаток.
    assert raw["alive"] is True
    cards = " ".join(n["text"] for n in await db.get_notifications(va))
    assert "Орды осталось" in cards, cards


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
    gold_before = {vk: (await db.get_player(vk))["gold"] for vk in (va, vb)}
    from game.sweepers import _process_march
    for march in await db.finish_marches_due(int(time.time()) + 10 ** 9):
        await _process_march(march)
    # Орда при смерти; у дружинника больше урона, чем у главы-инициатора.
    raw = await db.get_arch_kurgan_state()
    raw["remaining_army"] = {"arch_inf": 1}
    raw["player_damage"] = {str(va): 1000, str(vb): 5000}
    raw["pool"] = {"grain": 7, "gold": 10}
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
    # Добыча дружины едет домой обозом, как из чужого города: склад и казна
    # братчины тронутся только по возвращении ратей.
    for vk in (va, vb):
        back = [m for m in await db.get_marches(vk) if m["kind"] == "return"]
        assert back and back[0]["loot"], (vk, back)
        assert (await db.get_player(vk))["gold"] == gold_before[vk], vk
    # Знамя Орды — не инициатору, а тому, кто нанёс орде больше всех урона.
    assert "ordy" in await db.get_banners(vb), await db.get_banners(vb)
    assert "ordy" not in await db.get_banners(va), await db.get_banners(va)
    assert await db.get_artefacts(va), await db.get_artefacts(va)
    assert await db.get_artefacts(vb), await db.get_artefacts(vb)
    # Сокровищница орды разделена между всей дружиной и обнулена.
    assert st.get("pool") == {}, st.get("pool")
    for vk in (va, vb):
        notes = await db.get_notifications(vk)
        assert any("сокровищница" in n["text"].lower() for n in notes), [n["text"] for n in notes]
    notifs = await db.get_notifications(va)
    assert any("Архикурган ПАЛ" in n["text"] for n in notifs), notifs
    # У павшей орды остатка нет, и строки «Орды осталось: 0 воинов» перед
    # вестью о падении быть не должно — она читается нелепо.
    joined = " ".join(n["text"] for n in notifs)
    assert "Архикурган ПАЛ" in joined, joined
    assert "Орды осталось" not in joined, joined


def test_archkurgan_slain_grants_ordy_banner():
    asyncio.run(_slain())


async def _slain():
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_arch_slain.db")
    await db.init_db()
    vk = 999902
    # Огромная рать против почти пустой орды — орда истреблена с одного удара.
    await setup_player(vk, {"melee": 5000, "ranged": 3000, "carrier": 500})
    await set_arch_active(remaining={"arch_inf": 1}, arch_power=5000, escalation=1.0)
    # В становище орды — награбленное у городов; падёт орда — уйдёт победителю.
    raw = await db.get_arch_kurgan_state()
    raw["pool"] = {"grain": 500, "iron": 300}
    await db.set_arch_kurgan_state(raw)
    before = dict(await db.get_player(vk))
    out = await send(vk, "⚔ Атаковать Архикурган")
    assert "Рать выступила" in out, out
    from game.sweepers import _process_march
    for m in await db.finish_marches_due(int(time.time()) + 10 ** 9):
        await _process_march(m)
    joined = " ".join(n["text"] for n in await db.get_notifications(vk))
    assert "ПАЛ" in joined, joined
    assert "Орды осталось" not in joined, joined
    assert "Знамя Орды" in joined, joined
    # Что даёт знамя — в его карточке, а не припиской к вести (14.10).
    assert "+10%" not in joined, joined
    assert "Сокровищница орды взята" in joined, joined
    # Добыча падения и сокровищница едут одним обозом — и складываются,
    # а не перекрывают друг друга: раньше `update` подменял добычу
    # сокровищницей, и большая часть обоза терялась молча.
    # Орда 5 000 силы без эскалации: падение платит золото 3 000 и еды 2 000,
    # в сокровищнице — еды 500.
    assert "👹 Орды осталось" not in joined, joined
    assert "золото +3000" in joined, joined
    assert "еда +2000" in joined and "еда +500" in joined, joined
    for m in await db.finish_marches_due(int(time.time()) + 10 ** 9):
        await _process_march(m)
    home = await db.get_player(vk)
    assert home["gold"] - before["gold"] >= 3000, (before["gold"], home["gold"])
    assert home["grain"] - before["grain"] >= 2500, (before["grain"], home["grain"])
    banners = await db.get_banners(vk)
    assert "ordy" in banners, banners
    raw = await db.get_arch_kurgan_state()
    assert raw["alive"] is False
    assert raw["fallen_time"], raw
    assert raw.get("pool") == {}, raw.get("pool")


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
    # Орда бьётся толпой: её мощь в бою меньше заявленной (HORDE_DISCIPLINE).
    from game.archkurgan import HORDE_DISCIPLINE
    assert easy["power_d"] == max(1, int(round(horde_power(state) * HORDE_DISCIPLINE))), \
        (easy["power_d"], horde_power(state))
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


def test_pool_math():
    asyncio.run(_pool_math())


async def _pool_math():
    """Сокровищница орды: копится сама по часам, держит потолок и делится поровну."""
    from game.archkurgan import (ARCH_POOL_CAP_PER_RES, ARCH_POOL_PER_HOUR,
                                 ArchkurganState, accrue_pool, split_pool)

    now = time.time()
    # За пять часов пул набирает норму за пять часов — и только целыми часами.
    state = ArchkurganState(pool={}, last_pool_update=now - 5 * 3600)
    accrue_pool(state, now)
    for res, rate in ARCH_POOL_PER_HOUR.items():
        assert state.pool[res] == rate * 5, (res, state.pool)
    # Неполный час не тратится и не теряется: срок остаётся на месте.
    short = ArchkurganState(pool={}, last_pool_update=now - 60)
    accrue_pool(short, now)
    assert short.pool == {}, short.pool
    assert short.last_pool_update == now - 60, short.last_pool_update
    # Потолок: больше него не копится.
    capped = ArchkurganState(pool={"grain": ARCH_POOL_CAP_PER_RES - 3},
                             last_pool_update=now - 3600)
    accrue_pool(capped, now)
    assert capped.pool["grain"] == ARCH_POOL_CAP_PER_RES, capped.pool
    # Дележ сокровищницы: поровну на всех, остаток — по одному первым в списке.
    shares = split_pool({"gold": 10, "grain": 7}, [1, 2, 3])
    assert sum(s["gold"] for s in shares.values()) == 10
    assert sum(s["grain"] for s in shares.values()) == 7
    assert shares[1]["gold"] == 4 and shares[2]["gold"] == 3 and shares[3]["gold"] == 3, shares
    assert split_pool({}, [1, 2]) == {}
    print("  сокровищница копится сама, держит потолок и делится — OK")


def test_archkurgan_pool_grows_by_itself():
    asyncio.run(_pool_by_itself())


async def _pool_by_itself():
    """Тик копит сокровищницу сам, а запасы городов не трогает: волн нет."""
    from dataclasses import asdict
    from game.archkurgan import ARCH_POOL_PER_HOUR

    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_arch_pool.db")
    await db.init_db()
    vk = 999920
    await setup_player(vk, {"melee": 10})
    await db.save_resources(vk, {"gold": 1000, "wood": 1000, "grain": 1000,
                                 "stone": 1000, "iron": 1000, "silver": 777})
    now = time.time()
    state = ArchkurganState(spawn_time=now - 10 * 86400, grace_end=now - 100,
                            arch_power=1_000_000, escalation=1.0,
                            pool={}, last_pool_update=now - 3 * 3600)
    await db.set_arch_kurgan_state(asdict(state))
    from game.sweepers import _arch_kurgan_tick
    await _arch_kurgan_tick()
    raw = await db.get_arch_kurgan_state()
    assert raw["pool"].get("grain") == ARCH_POOL_PER_HOUR["grain"] * 3, raw["pool"]
    assert "silver" not in raw["pool"], raw["pool"]
    # Запасы города целы: волн больше нет.
    player = await db.get_player(vk)
    assert player["grain"] == 1000 and player["silver"] == 777, dict(player)
    notifs = await db.get_notifications(vk)
    assert not any("волну" in n["text"] for n in notifs), [n["text"] for n in notifs]
    print("  сокровищница копится сама, запасы городов целы — OK")


def test_horde_fights_without_formation():
    asyncio.run(_no_formation())


async def _no_formation():
    """Орда дерётся толпой: без счётчиков родов, а тыл рати идёт отдельно."""
    from game.battle import MAX_ROUNDS, turn_battle
    atk = {"melee": 200}
    horde = {"ranged": 1000}
    plain = turn_battle(dict(atk), dict(horde), 1000, 1000, MAX_ROUNDS)
    wild = turn_battle(dict(atk), dict(horde), 1000, 1000, MAX_ROUNDS,
                       def_undisciplined=True)
    # Таблицы перевесов рода над родом в игре больше нет — ни у рати, ни
    # у толпы: в ходах нет ни счётчиков, ни процентов бонуса.
    for row in plain["turns"] + wild["turns"]:
        for gone in ("counter_a", "counter_d", "bonus_a", "bonus_d"):
            assert gone not in row, (gone, sorted(row))
    # А вот построение у толпы не работает: пехотный щит выключен, и в первом же
    # ходу оборона теряет больше, чем такая же дисциплинированная (в первом —
    # нарочно: позже у толпы рать сдаётся раньше и «успевает» сберечь людей).
    assert wild["turns"][0]["defenders"] < plain["turns"][0]["defenders"], (
        wild["turns"][0], plain["turns"][0])

    # Рать игрока ведёт бой по правилам: тыл (обоз, лекари) стоит за строем и
    # в победном бою не гибнет, а сами боевые рода держат удар.
    from game.archkurgan import (ArchkurganState, resolve_archkurgan_battle)
    from game.estates import attack_power
    army = {"melee": 5000, "ranged": 3000, "carrier": 500, "healer": 100}
    state = ArchkurganState(arch_power=5000, escalation=1.0,
                            remaining_army={"arch_inf": 1})
    rep = resolve_archkurgan_battle(state, dict(army), attack_power(army))
    assert rep["won"], rep
    assert not any(rep["losses_a"].get(c) for c in ("carrier", "healer", "caster")), \
        rep["losses_a"]
    print("  орда без строя, тыл рати за строем — OK")


def test_arch_attack_power_counts_priests():
    """Сила удара по орде включает молитву жрецов — и в соло, и в сборе."""
    from game.archkurgan import arch_attack_power
    from game.battle import caster_bonus_for
    from game.estates import attack_power
    army = {"melee": 400, "ranged": 100, "caster": 20}
    plain = attack_power(army)
    full = arch_attack_power(army)
    assert full > plain, (full, plain)
    expected = round(plain * (1 + caster_bonus_for(20)))
    assert abs(full - expected) <= 1, (full, expected)
    # Аналогично учитывается и двор волхвов, и знамя.
    assert arch_attack_power(army, vol={"attack": 0.05, "health": 0.05}) > full
    print("  сбор на орду считает молитву жрецов — OK")


def test_pool_reset_on_rebirth():
    asyncio.run(_pool_rebirth())


async def _pool_rebirth():
    """Возрождённая орда начинает с пустого становища."""
    from game.archkurgan import tick_archkurgan
    now = time.time()
    state = ArchkurganState(spawn_time=now - 40 * 86400, grace_end=now - 30 * 86400,
                            alive=False, fallen_time=now - 20 * 86400,
                            pool={"gold": 5000})
    out = tick_archkurgan(state, now, server_arch_power=7000)
    assert out.alive is True, out.alive
    assert out.pool == {}, out.pool
    print("  возрождение орды обнуляет становище — OK")


def test_respawn_window_holds_once_rolled():
    asyncio.run(_respawn_window())


async def _respawn_window():
    """Срок возврата орды выпадает один раз — в миг падения — и держится 10–14 дней."""
    from game.archkurgan import (
        ARCHKURGAN_RESPAWN_MAX_DAYS, ARCHKURGAN_RESPAWN_MIN_DAYS,
        ArchkurganState, mark_fallen, respawn_at_of, tick_archkurgan,
    )
    now = time.time()
    state = ArchkurganState(spawn_time=now - 30 * 86400, grace_end=now - 20 * 86400,
                            remaining_army={"arch_inf": 100})
    mark_fallen(state, now)
    days = (state.respawn_at - now) / 86400
    assert ARCHKURGAN_RESPAWN_MIN_DAYS <= days <= ARCHKURGAN_RESPAWN_MAX_DAYS, days
    assert state.remaining_army == {}, state.remaining_army
    print("  падение назначает срок возврата в 10–14 дней — OK")

    # До срока орда спит, и бросок не делается заново.
    early = ArchkurganState(alive=False, fallen_time=now - 11 * 86400,
                            respawn_at=now + 86400)
    out = tick_archkurgan(early, now, server_arch_power=7000)
    assert out.alive is False, out.alive
    assert out.respawn_at == now + 86400, out.respawn_at
    print("  до назначенного срока орда не встаёт — OK")

    # Срок вышел — орда встаёт с пустым становищем и неделей покоя.
    late = ArchkurganState(alive=False, fallen_time=now - 12 * 86400,
                           respawn_at=now - 60, pool={"gold": 900})
    out = tick_archkurgan(late, now, server_arch_power=7000)
    assert out.alive is True, out.alive
    assert out.respawn_at is None, out.respawn_at
    assert out.pool == {}, out.pool
    assert out.grace_end - now > 6 * 86400, out.grace_end
    print("  по истечении срока орда пробуждается с неделей покоя — OK")

    # Старая запись без срока: он считается от дня падения, а не от «сейчас».
    legacy = ArchkurganState(alive=False, fallen_time=now - 15 * 86400)
    assert respawn_at_of(legacy) - legacy.fallen_time == 10 * 86400
    out = tick_archkurgan(legacy, now, server_arch_power=7000)
    assert out.alive is True, out.alive
    print("  запись без срока возвращается по сроку от дня падения — OK")


def test_revival_is_announced_once():
    asyncio.run(_revival_announced())


async def _revival_announced():
    """О возвращении орды игрок узнаёт вестью — и весть одна."""
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_arch_revival.db")
    await db.init_db()
    vk = 999912
    await setup_player(vk, {"melee": 100})
    now = time.time()
    state = ArchkurganState(
        spawn_time=now - 20 * 86400, grace_end=now - 13 * 86400,
        alive=False, fallen_time=now - 12 * 86400, respawn_at=now - 60,
        arch_power=5500, escalation=1.2, pool={"gold": 700})
    await db.set_arch_kurgan_state(state.__dict__)
    await _arch_kurgan_tick()
    raw = await db.get_arch_kurgan_state()
    assert raw["alive"] is True, raw["alive"]
    assert raw["respawn_at"] is None, raw["respawn_at"]
    notifs = await db.get_notifications(vk)
    assert any("Архикурган пробудился" in n["text"] for n in notifs), notifs
    # Вторая проверка: живая орда не шлёт весть о пробуждении заново.
    await _arch_kurgan_tick()
    notifs = await db.get_notifications(vk)
    assert len([n for n in notifs if "Архикурган пробудился" in n["text"]]) == 1, notifs
    print("  о возвращении орды приходит одна весть — OK")


def test_loss_lines_name_the_wounded():
    """Потери штурма называют общее число выбывших до лечения.

    Род, выхоженный целиком, иначе виден только у лекарей — и кажется, будто
    птиц воскрешают без потерь.
    """
    lines = _archkurgan_loss_lines({"losses_a": {"melee": 205, "cavalry": 281},
                                    "saved_a": {"flying": 72}})
    assert lines[0] == "⚔ Выбыло из строя: 558", lines
    assert "⚔ Потери:" in lines, lines
    assert "💚 Лекари вернули в строй:" in lines, lines
    assert any("ловчие птицы +72" in ln for ln in lines), lines
    # Без лекарей общего числа нет: оно повторило бы сумму потерь.
    plain = _archkurgan_loss_lines({"losses_a": {"melee": 3}})
    assert not any("Выбыло из строя" in ln for ln in plain), plain
    assert any("пехота −3" in ln for ln in plain), plain
    print("  потери штурма называют выбывших до лечения — OK")


def test_fallen_horde_says_exact_wait():
    """Поверженная орда называет остаток срока, а не диапазон от падения.

    «Через 10–14 дней» — срок от дня падения: через неделю ожидания он врёт.
    Поверженная неделю назад орда должна отвечать остатком, а старая запись
    без назначенного срока — «со дня на день», а не выдуманным числом.
    """
    now = time.time()
    soon = ArchkurganState(alive=False, fallen_time=now - 8 * 86400,
                           respawn_at=now + 3.2 * 86400)
    left = int(soon.respawn_at - now)
    line = _archkurgan_return_message(soon, now)
    assert line == "💀 Архикурган уже повержен. Орда вернётся через {}.".format(
        fmt_wait(left)), line
    assert "10–14" not in line, line

    late = ArchkurganState(alive=False, fallen_time=now - 20 * 86400,
                           respawn_at=now - 3600)
    assert _archkurgan_return_message(late, now).endswith("со дня на день.")
    legacy = ArchkurganState(alive=False, fallen_time=now - 20 * 86400)
    assert _archkurgan_return_message(legacy, now).endswith("со дня на день.")
    print("  поверженная орда называет точный остаток срока — OK")


def test_archkurgan_horde_leaves_only_when_spent():
    """Орда не чует перевеса: с поля уходит, только когда строй иссяк.

    Раньше при пятикратной рати толпа разбегалась на третьем ходу, срезав
    лишь треть, и остаток — пращники с шаманами — стоял нетронутым. Теперь
    ею не считается «перелом» (`def_no_lead_rout`), и порог отхода — доля
    уцелевшего строя: за подход гибнет больше половины орды. Но и целиком
    она с одного удара не гибнет — иначе Архикурган падал бы первой же ратью.
    """
    from game.archkurgan import (
        ArchkurganState, arch_army_to_slots, generate_army_from_proportions,
        horde_battle_power, horde_size_for_power, resolve_archkurgan_battle,
    )
    from game.battle import engine_losses, split_army, turn_battle
    from game.balance import ARCH_DAMAGE_COEF, HORDE_UNDISCIPLINED, MAX_ROUNDS

    army = {"melee": 8000, "cavalry": 4000, "ranged": 2000, "flying": 300,
            "healer": 200, "carrier": 1000}
    state = ArchkurganState(arch_power=82000, escalation=1.5,
                            remaining_army=generate_army_from_proportions(
                                horde_size_for_power(82000)))
    total = sum(state.remaining_army.values())
    def_power = horde_battle_power(state)
    power = def_power * 5

    # Прежний ход боя — для сравнения: без флага орда уходит «переломом» рано.
    atk, sup = split_army(dict(army))
    horde = arch_army_to_slots(state.remaining_army)
    old = turn_battle(atk, horde, power, def_power, MAX_ROUNDS,
                      damage_coef=ARCH_DAMAGE_COEF, atk_support=sup,
                      def_undisciplined=HORDE_UNDISCIPLINED)
    assert old["retreat_why_d"] == "перелом", old["retreat_why_d"]
    old_cut = sum(engine_losses(old)[1].values())
    assert 0.25 * total < old_cut < 0.5 * total, (old_cut, total)

    report = resolve_archkurgan_battle(state, dict(army), power)
    cut = sum(report["losses_d"].values())
    assert cut >= 0.6 * total, (cut, total)
    assert cut < total, "орда не должна гибнуть целиком с одного удара"
    print("  при пятикратной рати орда уходит, только потеряв {:.0f}% — OK".format(
        100.0 * cut / total))


def test_archkurgan_pays_more_than_it_bites():
    """За удар орда платит золотом и тремя ресурсами, за падение — становищем.

    До 29.11 был один золотой ручей в 3 % мощи: за победный удар выходило
    около 3,7 тыс. золота, и штурм не отбивал и сотой доли павших воинов.
    Теперь доля золота вшестеро больше, сверх неё идут зерно, дерево
    и железо, а падение платит втрое–впятеро больше удара — и одинаково
    одиночной рати и сбору.

    С 30.11 ставка платится за целую орду, а удар получает её часть по числу
    убитых: добивание трёх сотен выживших больше не приносит те же 23,7 тыс.
    золота, что и разгром шестнадцати тысяч.
    """
    from game.archkurgan import (ArchkurganState, archkurgan_fall_loot,
                                 archkurgan_loot, horde_size_for_power)

    state = ArchkurganState(arch_power=82000, escalation=1.5)
    base = 82000 * 1.5
    full = horde_size_for_power(82000)
    blow = archkurgan_loot(state, full, full)
    assert set(blow) == {"gold", "grain", "wood", "iron"}, blow
    # Ставки — из balance: золото 18 %, зерно 20 %, дерево 14 %, железо 12 %.
    assert blow["gold"] >= 0.15 * base, blow
    for res in ("grain", "wood", "iron"):
        assert blow[res] >= 0.10 * base, (res, blow)
    # Половина орды — половина платы, три сотни из шестнадцати тысяч — около
    # двух процентов: за удар платит доля убитых, а не факт победы.
    half = archkurgan_loot(state, full // 2, full)
    assert abs(half["gold"] * 2 - blow["gold"]) <= 2, (half, blow)
    sliver = archkurgan_loot(state, 300, full)
    assert sliver["gold"] < blow["gold"] / 50, (sliver, blow)
    for res in ("grain", "wood", "iron"):
        assert sliver[res] < blow[res] / 50, (res, sliver)
    assert archkurgan_loot(state, 0, full) == {}
    assert archkurgan_loot(state, full, 0)["gold"] == blow["gold"], \
        "остатка в записи нет — знаменатель целая орда"
    # Округление вниз отнимает не больше двух единиц на ресурс: удар по почти
    # целой орде не теряет сотни из-за целых чисел.
    almost = archkurgan_loot(state, full - 1, full)
    for res, amount in blow.items():
        assert amount - almost[res] <= 2, (res, amount, almost)
    # Остаток в записи больше расчётной орды (правили вручную): знаменатель —
    # он, иначе удар по десятой части стоявших платил бы полную ставку.
    assert archkurgan_loot(state, full, full * 2)["gold"] <= blow["gold"] // 2
    fall = archkurgan_fall_loot(state)
    assert fall["silver"] > 0, fall
    assert fall["gold"] >= 3 * blow["gold"], (fall, blow)
    assert fall["grain"] > blow["grain"], (fall, blow)
    # Эскалация поднимает плату: орда растёт — и платит больше.
    later = ArchkurganState(arch_power=82000, escalation=2.5)
    assert archkurgan_loot(later, full, full)["gold"] > blow["gold"]
    print("  удар платит золото {} и три ресурса (три сотни из {} — {}), "
          "падение — {}: OK".format(blow["gold"], full, sliver["gold"], fall["gold"]))


def test_archkurgan_pursuit_cuts_down_the_fleeing():
    """Погоня рубит бегущих по кратности рати, а не только 8% конницы.

    Конная погоня упиралась в численность конницы: с четырёх тысяч всадников
    добивала сотню тел, и тыл орды уходил целым. Теперь доля добитых —
    от перевеса (`PURSUIT_EDGE_SHARE` на каждую кратность, не больше
    `PURSUIT_EDGE_CAP`), и это списывается с орды, а не только с отчёта.
    """
    from game.archkurgan import (
        ArchkurganState, arch_army_to_slots, generate_army_from_proportions,
        horde_battle_power, horde_size_for_power, resolve_archkurgan_battle,
    )
    from game.battle import split_army, turn_battle
    from game.balance import ARCH_DAMAGE_COEF, HORDE_UNDISCIPLINED, MAX_ROUNDS

    army = {"melee": 8000, "cavalry": 4000, "ranged": 2000, "flying": 300,
            "healer": 200, "carrier": 1000}
    state = ArchkurganState(arch_power=82000, escalation=1.5,
                            remaining_army=generate_army_from_proportions(
                                horde_size_for_power(82000)))
    def_power = horde_battle_power(state)
    atk, sup = split_army(dict(army))

    def fight(**flags):
        return turn_battle(atk, arch_army_to_slots(state.remaining_army),
                           def_power * 5, def_power, MAX_ROUNDS,
                           damage_coef=ARCH_DAMAGE_COEF, atk_support=sup,
                           def_undisciplined=HORDE_UNDISCIPLINED, **flags)

    # Без добивания от перевеса: погоня та же, что в поле, — проценты.
    plain = fight(def_no_lead_rout=True)
    small = sum((plain.get("pursuit_kills_d") or {}).values())
    # С добиванием: гибнет около половины уходящих — и это потолок.
    bite = fight(def_no_lead_rout=True, pursuit_by_edge=True)
    killed = sum((bite.get("pursuit_kills_d") or {}).values())
    left = bite["defenders_left"]
    assert killed >= 0.4 * (killed + left), (killed, left)
    assert killed <= 0.55 * (killed + left), "больше половины уходящих не догнать"
    assert small < killed / 5, (small, killed)

    # И эти смерти идут в потери орды: иначе следующий удар встретит убитых.
    report = resolve_archkurgan_battle(state, dict(army), def_power * 5)
    assert sum(report["losses_d"].values()) >= killed, (report["losses_d"], killed)
    print("  погоня добивает {} бегущих вместо {} — OK".format(killed, small))


def main():
    """Раннер запускает файл целиком — здесь и прогоняются все проверки."""
    checks = [name for name in sorted(globals()) if name.startswith("test_")]
    for name in checks:
        globals()[name]()
        print("  ✓ {}".format(name))
    print("\nТЕСТЫ АРХИКУРГАНА ПРОЙДЕНЫ: {} проверок".format(len(checks)))


main()