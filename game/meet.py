# -*- coding: utf-8 -*-
"""Встречный бой: рать выходит навстречу врагу, идущему на город.

Как это работает
----------------
1. Чужая рать идёт на город. Как только она входит в зону дозора города
   (радиус Гильдии разведчиков), оборона получает предупреждение: кто идёт,
   с чем и когда будет (``alert_incoming``).
2. Обороняющийся может выйти своей ратью навстречу (``try_meet``). Тогда
   заводят марш ``kind="meet"`` с целью ``target_kind="march"`` — рать идёт
   к текущей точке врага, и пути сходятся.
3. ``process_meetings`` каждые несколько секунд сверяет позиции обеих ратей и,
   как только они сходятся ближе ``MEET_RADIUS``, разрешает бой в чистом поле.

Правила (чтобы механику нельзя было абузить)
--------------------------------------------
* Встретить можно только рать, идущую **именно на твой город**: цель выбирается
  по координатам города обороняющегося, а не по «любой чужой рати».
* Встретить можно только то, что видит дозор: без Гильдии разведчиков
  предупреждения и выхода нет.
* Своих и союзников встречать нельзя.
* Навстречу выходит не больше одной рати: пока она в поле, вторую не отправить.
* **Токен-отряд не спасает город.** Если встреча проиграна, атакующая рать
  продолжает поход (если уцелела хотя бы половина — см. ``MEET_CONTINUE_MIN_SHARE``).
  Проиграть бой одним пехотинцем и «задержать» целую армию нельзя.
* Если атакующий победил, но рать обескровлена (уцелело меньше половины), поход
  срывается сам — добивать его о стены он не пойдёт.
* Встреча не отменяет стены: если рати не сошлись до подхода к городу, бой идёт
  как обычный штурм.
"""
import time

import config
import db
from game import claim, outcome
from game.buildings import patrol_radius
from game.scouting import position_of

# Рати, идущие на город, о которых стоит предупреждать.
HOSTILE_KINDS = {"attack", "rob", "slaves"}


def _fmt(seconds: int) -> str:
    seconds = max(0, int(seconds))
    if seconds < 60:
        return "{} с".format(seconds)
    if seconds < 3600:
        return "{} мин".format(seconds // 60)
    return "{} ч {} мин".format(seconds // 3600, (seconds % 3600) // 60)


def _army_txt(army: dict) -> str:
    from game.units import UNIT_BY_CODE
    parts = ["{} ×{}".format(UNIT_BY_CODE[s].title if UNIT_BY_CODE.get(s) else s, c)
             for s, c in (army or {}).items() if c]
    return ", ".join(parts) or "войска нет"


async def _origins(vk_ids) -> dict:
    """Стартовые точки (домашние города) владельцев ратей для position_of."""
    out = {}
    for vk in vk_ids:
        if vk in out:
            continue
        p = await db.get_player(vk)
        if not p:
            out[vk] = (100, 100)
            continue
        out[vk] = (p["map_x"] if p["map_x"] is not None else 100,
                   p["map_y"] if p["map_y"] is not None else 100)
    return out


async def _is_friendly(vk_a: int, vk_b: int) -> bool:
    """Свои, однобратчины и союзники — встречать друг друга им нельзя."""
    if int(vk_a) == int(vk_b):
        return True
    ca = await db.get_member_clan(vk_a)
    cb = await db.get_member_clan(vk_b)
    if not ca or not cb:
        return False
    if int(ca["id"]) == int(cb["id"]):
        return True
    rel = await db.get_diplomacy(ca["id"], cb["id"])
    return bool(rel and rel["kind"] in ("alliance", "ally"))


async def _guild_radius(vk_id: int) -> int:
    """На сколько клеток вокруг города видит дозор.

    «Набат» бьёт дальше: весть о чужой рати приходит раньше, а с ней и время
    выйти навстречу.
    """
    from game.sciences import recon_multiplier

    levels = await db.get_levels(vk_id)
    guild = levels.get("scout_guild", {}).get("level", 0) or 0
    if guild <= 0:
        return 0
    radius = patrol_radius(guild)
    radius *= recon_multiplier(await db.get_sciences(vk_id))
    # «Сторожевая черта» братчины: дозор бьёт дальше, и весть о чужой рати
    # приходит с запасом времени — как раз чтобы выйти навстречу.
    return int(round(radius * (await db.keep_bonuses(vk_id))["recon"]))


async def _visible_incoming(come_for: int, now: int) -> list:
    """Чужие враждебные рати, идущие на город игрока и видимые его дозором."""
    player = await db.get_player(come_for)
    if not player:
        return []
    px = player["map_x"] if player["map_x"] is not None else 100
    py = player["map_y"] if player["map_y"] is not None else 100
    radius = await _guild_radius(come_for)
    if radius <= 0:
        return []
    marches = await db.get_active_marches(now)
    origins = await _origins({int(m["vk_id"]) for m in marches})
    out = []
    for m in marches:
        if m["kind"] not in HOSTILE_KINDS:
            continue
        if int(m["vk_id"]) == int(come_for):
            continue
        if int(m["x"]) != int(px) or int(m["y"]) != int(py):
            continue  # это не поход на наш город
        if await _is_friendly(come_for, int(m["vk_id"])):
            continue
        fx, fy = origins[int(m["vk_id"])]
        m = dict(m, from_x=fx, from_y=fy)
        cx, cy = position_of(m, now)
        if max(abs(cx - px), abs(cy - py)) > radius:
            continue
        out.append(dict(m, cx=cx, cy=cy))
    return out


async def incoming_targets(vk_id: int, now: int | None = None) -> list:
    """Чужие рати, идущие на город игрока и видимые его дозором.

    То же, что видит предупреждение «🚨 идёт рать» — этим пользуется и экран
    «🗺 Походы»: по списку строятся кнопки «⚔ Встретить».
    """
    import time as _t
    return await _visible_incoming(int(vk_id), now or int(_t.time()))


async def alert_incoming(now: int | None = None) -> int:
    """Предупредить города о ратях, вошедших в их дозор. Возвращает число новых."""
    from game.messaging import notify
    from vkbottle import Keyboard, Text

    now = now or int(time.time())
    marches = await db.get_active_marches(now)
    if not marches:
        return 0
    cities = {}
    viewers = {}
    deception = {}
    sent = 0
    for m in marches:
        if m["kind"] not in HOSTILE_KINDS or m.get("alerted"):
            continue
        key = (int(m["x"]), int(m["y"]))
        if key not in cities:
            cities[key] = await db.get_city_at(int(m["x"]), int(m["y"]))
        city = cities[key]
        if not city or int(city["vk_id"]) == int(m["vk_id"]):
            continue
        target_vk = int(city["vk_id"])
        visible = await _visible_incoming(target_vk, now)
        mine = next((t for t in visible if int(t["id"]) == int(m["id"])), None)
        if mine is None:
            continue
        owner = await db.get_player(m["vk_id"])
        owner_name = (owner["name"] if owner else "Неизвестный")
        # Состав идущей рати дозор считает на глаз: гильдия разведчиков
        # считает лучше, чужая Тайная служба — хуже (см. game/intel.py).
        from game import intel
        if viewers.get(target_vk) is None:
            viewers[target_vk] = await intel.viewer_intel(target_vk)
        if deception.get(int(m["vk_id"])) is None:
            deception[int(m["vk_id"])] = await intel.target_deception(int(m["vk_id"]))
        spread = intel.spread_of(viewers[target_vk], deception.get(int(m["vk_id"])))
        # Жребий доклада один на час и на рать (game/intel.report_rng):
        # весть о ней не меняется оттого, сколько раз её перечитать.
        seen_total = intel.approx_total(
            sum((m.get("army") or {}).values()), spread,
            rng=intel.report_rng("incoming", m["id"]))
        # Донесение — живой оценкой: «около тысячи воинов», без числа до воина.
        await notify(
            target_vk,
            "🚨 На «{}» идёт рать!\n"
            "«{}» ведёт рать — {} ({}).\n"
            "Сейчас у ({},{}), прибудет через {}."
            .format(city["city_name"] or "город", owner_name,
                    intel.living_total(seen_total, spread), intel.intel_phrase(spread),
                    mine["cx"], mine["cy"], _fmt(m["ready_at"] - now)),
            keyboard=Keyboard().row().add(Text("⚔ Встретить")).add(Text("🗺 Походы")).get_json(),
        )
        # Разведчик братчины видит то же, что и сам город: дозор города — это
        # его глаза, и весть о рати идёт ему, а без чина — главе.
        clan = await db.get_member_clan(target_vk)
        if clan:
            from game.clan_rights import watch_vk
            watch = watch_vk(clan)
            if watch and watch != target_vk:
                await notify(
                    watch,
                    "👁 Дозор братчины: рать идёт на «{}».\n"
                    "«{}» ведёт рать — {} ({}).\n"
                    "Сейчас у ({},{}), прибудет через {}."
                    .format(city["city_name"] or "город", owner_name,
                            intel.living_total(seen_total, spread), intel.intel_phrase(spread),
                            mine["cx"], mine["cy"], _fmt(m["ready_at"] - now)),
                )
        # Помечаем один раз: иначе дозор слал бы предупреждение каждые 5 секунд.
        await db.execute_update("UPDATE marches SET alerted = 1 WHERE id = ?", (m["id"],))
        sent += 1
    return sent


async def _fight_meet(meet: dict, atk: dict, x: int, y: int, now: int,
                      claimed: bool = False) -> None:
    """Столкновение встречных ратей: бой в чистом поле и его последствия.

    Перед боем обе рати берутся заявкой. Свою встречу (`meet`) забирает тот,
    кто её разрешает: сюда её приносит либо задачник по прибытии
    (`claimed=True` — строку он уже забрал), либо дозорный проход
    `process_meetings` (берём заявкой здесь; если строку уже забрал
    задачник — бой ведёт он, не мы).
    Чужой поход держит `game.claim`: бой длится десятки `await`, и за это
    время рать могла созреть и уехать домой своим ходом — тогда остатки от
    нашей сечи поехали бы вторым рейсом.
    """
    from game.artefacts import artefact_bonuses
    from game.banners import banner_effects
    from game.battle import resolve_pvp, split_army
    from game.messaging import notify, kb_battle_detail
    from game.resolve import (_hero_kwargs, _heroes_outcome_after_battle,
                              _schedule_returns, _volkhvy_buffs_for, field_report)

    dvk, avk = int(meet["vk_id"]), int(atk["vk_id"])
    # Заявка на встречу: строку уже мог забрать задачник — тогда бой ведёт он.
    if not claimed and not await db.delete_march_by_id(meet["id"]):
        return
    enemy = await claim.take("march", int(atk["id"]), int(atk.get("ready_at") or 0),
                             vk_id=avk, now=now)
    if enemy is None:
        # Неприятеля на месте уже нет (ушёл своим ходом или его бьёт кто-то
        # ещё): бой против призрака не ведём, рать возвращается домой.
        await _schedule_returns([(dvk, dict(meet.get("army") or {}))], x, y)
        await notify(dvk, "⚔ Рать вышла навстречу, но бой не состоялся: неприятеля "
                          "на месте уже нет — возвращаемся домой.")
        return
    # Бой идёт под заявкой: сбой отпустит чужой поход — он пойдёт своим путём.
    async with claim.guard(enemy):
        d_army = {s: c for s, c in (meet.get("army") or {}).items() if c}
        a_army = {s: c for s, c in (atk.get("army") or {}).items() if c}
        a_total, d_total = sum(a_army.values()), sum(d_army.values())
        meet_ref = "march:{}".format(meet["id"])
        atk_ref = "march:{}".format(atk["id"])
        combat_a, support_a = split_army(a_army)

        a_art = artefact_bonuses(await db.get_artefacts(avk))
        d_art = artefact_bonuses(await db.get_artefacts(dvk))
        a_banner = banner_effects(await db.get_banners(avk))
        d_banner = banner_effects(await db.get_banners(dvk))
        report = resolve_pvp(
            combat_a, support_a, d_army, 0,
            atk_learned=await db.get_sciences(avk),
            def_learned=await db.get_sciences(dvk),
            atk_art_attack=a_art["attack"], atk_art_carry=a_art["carry"],
            def_art_defense=d_art["defense"],
            atk_banner_mult=a_banner["attack"], def_banner_mult=d_banner["defense"],
            atk_buffs=await _volkhvy_buffs_for(avk),
            def_buffs=await _volkhvy_buffs_for(dvk),
            march_kind="meet",
            # Обе рати в открытом поле: ни стен, ни ворот — равенство сил не должно
            # решаться в чью-то пользу «по умолчанию».
            field=True,
            # Рати сошлись вот на этой клетке — отсюда зачин берёт рельеф и погоду.
            place=(x, y),
            **await _hero_kwargs(avk, atk_ref, a_army, "atk"),
            **await _hero_kwargs(dvk, meet_ref, d_army, "def"),
        )

    # Потери обеих ратей — одним помощником (game/outcome), как в любом бою.
    await outcome.apply_battle_outcome(report.get("losses_a"), field=a_army)
    await outcome.apply_battle_outcome(report.get("losses_d"), field=d_army)
    a_surv = {s: c for s, c in a_army.items() if c}
    d_surv = {s: c for s, c in d_army.items() if c}
    attacker_won = bool(report["won"])
    # Продолжит ли атакующий поход: только если победил и не слишком поредел.
    keep_going = attacker_won and a_total > 0 and sum(a_surv.values()) >= \
        config.MEET_CONTINUE_MIN_SHARE * a_total

    # Чужая строка ещё наша? Победивший поход обновляем заявкой, побеждённый
    # снимаем; если строки уже нет — остатки домой не отправляем: они уехали
    # своим ходом, а второй рейс их бы удвоил.
    if keep_going:
        # Поле боя отняло время: рать подойдёт к городу позже.
        enemy_kept = await claim.settle(enemy, a_surv, delay_sec=config.MEET_DELAY_SEC)
    else:
        enemy_kept = await claim.settle(enemy)                   # поход сорван
    await _schedule_returns([(dvk, d_surv)], x, y)
    if not keep_going and enemy_kept:
        await _schedule_returns([(avk, a_surv)], x, y)

    # Витязи: обе рати дрались. Если поход продолжается — уцелевших берём снова.
    await _heroes_outcome_after_battle(avk, atk_ref, a_army, attacker_won, release=True)
    await _heroes_outcome_after_battle(dvk, meet_ref, d_army, not attacker_won, release=True)
    if keep_going:
        from game.heroes import heroes_for_army
        codes = heroes_for_army(await db.get_heroes(avk), a_surv)
        if codes:
            await db.bind_heroes(avk, atk_ref, codes)
    if attacker_won:
        await db.add_win(avk)
    else:
        await db.add_win(dvk)

    a_loss_txt = _army_txt({s: c for s, c in (report["losses_a"] or {}).items() if c})
    d_loss_txt = _army_txt({s: c for s, c in (report["losses_d"] or {}).items() if c})
    a_alive = a_total > 0 and bool(a_surv)
    a_end = "остатки возвращаются домой" if a_alive else "рать полегла на поле — домой идти некому"
    city = await db.get_city_at(int(atk["x"]), int(atk["y"]))
    city_name = (city["city_name"] if city else None) or "город"
    # Что стало с походом после встречи — единственное, чего нет в карточке
    # боя: потери и исход игрок видит в ней, а судьбу похода называем словами.
    if not enemy_kept:
        # Строку у нас перехватили: поход разрешён своим ходом. Весть об этом
        # честнее выдуманной задержки — в базе уже другой расклад.
        d_tail = "Неприятель ушёл своим ходом — бой на его поход уже не повлиял."
        a_tail = "Твой поход разрешён раньше — этот бой его уже не меняет."
    elif attacker_won and keep_going:
        d_tail = ("Неприятель потерял {} и идёт дальше на «{}»; рать его "
                  "задержалась на поле.".format(a_loss_txt, city_name))
        a_tail = ("Поход на «{}» продолжается — рать задержалась на {}."
                  .format(city_name, _fmt(config.MEET_DELAY_SEC)))
    elif attacker_won:
        d_tail = ("Неприятель обескровлен ({}) — поход на «{}» сорван."
                  .format(a_loss_txt, city_name))
        a_tail = ("Своя рать поредела — поход на «{}» отменён, возвращаемся домой."
                  .format(city_name))
    else:
        d_tail = ("Вражеская рать разбита в поле! Вылазка потеряла {}. "
                  "Поход на «{}» сорван, {}.".format(d_loss_txt, city_name, a_end))
        a_tail = "Поход на «{}» провален, {}.".format(city_name, a_end)
    # Разбор сечи обеим сторонам: короткое извещение говорит, что дальше с походом,
    # а расстановка, картина боя и летопись ходов ждут за кнопкой «Полный отчёт».
    label = "поле у ({},{})".format(x, y)
    a_id, _a_full, a_card = await field_report(
        avk, report, label, True, "meet",
        "Встречный бой у ({},{}): {}".format(x, y, "победа" if attacker_won else "поражение"))
    d_id, _d_full, d_card = await field_report(
        dvk, report, label, False, "meet",
        "Встречный бой у ({},{}): {}".format(x, y, "поражение" if attacker_won else "победа"))
    await notify(dvk, d_card + "\n" + d_tail, kind="battle",
                 keyboard=kb_battle_detail(d_id))
    await notify(avk, a_card + "\n" + a_tail, kind="battle",
                 keyboard=kb_battle_detail(a_id))


async def process_meetings(now: int | None = None) -> int:
    """Столкнуть вышедшие навстречу рати с теми, кто идёт на город."""
    from game.messaging import notify
    from game.resolve import _schedule_returns

    now = now or int(time.time())
    marches = await db.get_active_marches(now)
    by_id = {int(m["id"]): m for m in marches}
    origins = await _origins({int(m["vk_id"]) for m in marches})
    done = 0
    for m in marches:
        if m["kind"] != "meet" or m.get("target_kind") != "march":
            continue
        target_id = int(m.get("target_id") or 0)
        atk = by_id.get(target_id)
        if atk is None:
            # Неприятеля уже нет (доехал или повернул) — своя рать возвращается.
            await db.delete_march_by_id(m["id"])
            await _schedule_returns([(int(m["vk_id"]), m["army"])], m["x"], m["y"])
            await notify(int(m["vk_id"]), "⚔ Рать вышла навстречу, но неприятеля уже нет — возвращаемся домой.")
            done += 1
            continue
        fx, fy = origins[int(m["vk_id"])]
        ax, ay = origins[int(atk["vk_id"])]
        mpos = position_of(dict(m, from_x=fx, from_y=fy), now)
        apos = position_of(dict(atk, from_x=ax, from_y=ay), now)
        if max(abs(mpos[0] - apos[0]), abs(mpos[1] - apos[1])) <= config.MEET_RADIUS:
            try:
                await _fight_meet(m, atk, apos[0], apos[1], now)
            except Exception:
                # Сбой в бою: встретившая рать возвращается домой, чтобы не пропала.
                # Строку мог снять и сам бой — тогда удаление вернёт 0 строк и
                # второй рейс не поедет.
                if await db.delete_march_by_id(m["id"]):
                    await _schedule_returns([(int(m["vk_id"]), m["army"])], m["x"], m["y"])
                raise
            done += 1
    return done


async def resolve_meet_arrival(march) -> None:
    """Вылазка дошла до точки, а боя не случилось: бьём, если враг рядом, иначе домой.

    Вызывается из обработки маршей, когда марш ``kind="meet"`` прибыл: строка
    из ``marches`` уже удалена, поэтому бой ведём по текущим данным.
    """
    from game.messaging import notify
    from game.resolve import _schedule_returns

    now = int(time.time())
    target_id = int(march.get("target_id") or 0)
    atk = await db.get_march_by_id(target_id)
    if atk:
        atk = dict(atk)
        origins = await _origins({int(atk["vk_id"])})
        fx, fy = origins[int(atk["vk_id"])]
        ax, ay = position_of(dict(atk, from_x=fx, from_y=fy), now)
        if max(abs(ax - int(march["x"])), abs(ay - int(march["y"]))) <= config.MEET_RADIUS:
            # Строку встречи уже забрал задачник — разрешаем её мы.
            await _fight_meet(dict(march), atk, ax, ay, now, claimed=True)
            return
    await _schedule_returns([(int(march["vk_id"]), march["army"])], march["x"], march["y"])
    await notify(int(march["vk_id"]),
                 "⚔ Рать вышла навстречу, но разминулась с неприятелем — возвращается домой.")


async def meet_sweeper() -> None:
    """Фоновый свип: предупреждения о ратях и столкновения встречных ратей."""
    import asyncio
    from runtime import log

    while True:
        try:
            await asyncio.sleep(5)
            await alert_incoming()
            await process_meetings()
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 — свип не должен падать
            log.exception("meet_sweeper: %s", exc)


async def try_meet(message, player, x: int | None = None, y: int | None = None,
                   selected: dict | None = None, full: bool = True,
                   march_id: int | None = None) -> None:
    """Выйти своей ратью навстречу идущему на город врагу."""
    from game import worldmap
    from game.units import UNIT_BY_CODE
    from screens.common import fmt_duration

    vk_id = int(player["vk_id"])
    now = int(time.time())
    px = player["map_x"] if player["map_x"] is not None else 100
    py = player["map_y"] if player["map_y"] is not None else 100

    if await _guild_radius(vk_id) <= 0:
        await message.answer(
            "Гильдия разведчиков не видит дальше стен — о подходе врага\n"
            "ты узнаешь только по удару.")
        return
    for m in await db.get_active_marches(now):
        if int(m["vk_id"]) == vk_id and m["kind"] == "meet":
            await message.answer("Твоя рать уже вышла навстречу — дождись столкновения.")
            return

    targets = await _visible_incoming(vk_id, now)
    if march_id is not None:
        # Кнопка «⚔ Встретить N» с экрана «Походы»: бьём ровно по этой рати,
        # даже если на город идут несколько — перепутать цели нельзя.
        targets = [t for t in targets if int(t["id"]) == int(march_id)]
        if not targets:
            await message.answer(
                "⚔ Этой рати уже не видно: она вышла из дозора.")
            return
    if not targets:
        await message.answer(
            "🐎 На твой город сейчас никто не идёт — либо враг ещё вне дозора.")
        return
    if x is not None and y is not None and march_id is None:
        targets = [t for t in targets
                   if max(abs(t["cx"] - int(x)), abs(t["cy"] - int(y))) <= config.INTERCEPT_RADIUS]
    if not targets:
        await message.answer("В этой точке нет вражеских ратей, идущих на твой город.")
        return
    target = min(targets, key=lambda t: max(abs(t["cx"] - px), abs(t["cy"] - py)))

    army = await db.get_army(vk_id)
    if full or not selected:
        sent = {s: c for s, c in army.items() if c > 0}
    else:
        from screens.expeditions import select_army
        sent = select_army(army, selected, True)
    if not sent or not any(sent.values()):
        await message.answer("Всё войско в походе — выйти навстречу некем. Дождись возвращения.")
        return

    dur = worldmap.travel_seconds(px, py, target["cx"], target["cy"],
                                  config.MARCH_BASE_ATTACK, config.MARCH_PER_DIST_ATTACK,
                                  army=sent)
    # Заявка на войско: два нажатия подряд не должны вывести одну рать дважды.
    if not await db.take_army(vk_id, sent):
        await message.answer("Войско уже вышло — проверь свои рати в «Походах».")
        return
    try:
        march = await db.start_march(vk_id, int(target["cx"]), int(target["cy"]), sent,
                                     now + dur, kind="meet",
                                     target_kind="march", target_id=int(target["id"]))
    except Exception:
        await db.add_army_multi(vk_id, sent)
        await message.answer("Не удалось выйти навстречу: рать осталась дома.")
        return
    from game.heroes import heroes_for_army
    codes = heroes_for_army(await db.get_heroes(vk_id), sent)
    if codes:
        await db.bind_heroes(vk_id, "march:{}".format(march["id"]), codes)

    owner = await db.get_player(int(target["vk_id"]))
    owner_name = owner["name"] if owner else "Неизвестный"
    await message.answer(
        "⚔ Рать вышла навстречу «{}».\nСостав: {}\nВстреча ожидается через {} у ({},{})."
        .format(owner_name, ", ".join(
            "{} ×{}".format(UNIT_BY_CODE[s].title if UNIT_BY_CODE.get(s) else s, c)
            for s, c in sent.items()),
            fmt_duration(dur), target["cx"], target["cy"]))
