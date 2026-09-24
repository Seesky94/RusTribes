"""Фоновые задачи («sweeper'ы»): стройки, найм, исследования, экспедиции,
разведка, патрули, набеги, сборы, караваны, бэкапы, рынок.

Вынесено из main.py, чтобы диспетчер команд не тащил бесконечные циклы.
"""

import asyncio
import random
import time
from math import ceil
from pathlib import Path

import config
import db
from runtime import bot, log, GROUP_ID, BOT_HEARTBEAT_PATH, BOT_VK_PATH
from game import tick
from game import quests
from game import outcome
from game import worldmap
from game.buildings import (BUILDING_BY_CODE, city_storage_cap, patrol_radius,
                            antispy_catch_chance)
from game.sciences import SCIENCE_BY_CODE
from game.units import UNIT_BY_CODE
from game.messaging import notify, notify_clan_members, overflow_line, res_text
from game.resolve import (
    resolve_march, resolve_rally,
    station_garrison, handle_estate_capture_arrival,
)
from screens.common import RES_TITLES, ru_name, _as_dict, fmt_duration
from vkbottle import Keyboard, Text


# Пульс бота для сторожа (`scripts/watchdog.py`). Пути — из `runtime.py`: игра и
# сторож должны смотреть на одни и те же файлы, а не на свои копии путей.
# Файлов два, потому что по одному не отличить беду от беды: «жив» — это про
# процесс и цикл событий, «ВК отвечает» — про сеть и токен. Сторож поднимает бота
# по первому (завис — значит надо убить и запустить заново), а по второму только
# пишет в свой лог: упавший на минуту домашний интернет перезапуском не лечится,
# поллинг сам переподключится (см. `poll_loop` в main.py).
BOT_HEARTBEAT_SEC = 30
BOT_VK_CHECK_SEC = 60
# Про молчащий ВК пишем не каждую минуту, а сначала и потом раз в десять минут:
# суточный лог не должен превращаться в одну повторяющуюся строку.
BOT_VK_OFFLINE_REMIND_SEC = 600


def _touch_pulse(path):
    """Отметка времени последнего признака жизни (доли секунды не нужны)."""
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(str(int(time.time())), encoding="ascii")
    except OSError as exc:
        log.warning("пульс: не удалось записать %s — %s", path, exc)


async def heartbeat_sweeper():
    """Пульс для сторожа: «жив» каждые 30 с, «ВК отвечает» — раз в минуту."""
    offline_since = 0
    last_vk_ok = 0.0
    last_offline_note = 0.0
    while True:
        try:
            # Пульс пишем до сна: сторож, поднимающий бота, ждёт его появления
            # сразу, а не через полминуты — иначе сам себя разбудит повторно.
            _touch_pulse(BOT_HEARTBEAT_PATH)
            await asyncio.sleep(BOT_HEARTBEAT_SEC)
            if time.time() - last_vk_ok < BOT_VK_CHECK_SEC:
                continue
            try:
                await bot.api.request("groups.getLongPollServer", {"group_id": GROUP_ID})
            except Exception as exc:
                now = time.time()
                if not offline_since:
                    offline_since = now
                    last_offline_note = now
                    log.warning("пульс: ВК не отвечает — %s", exc)
                elif now - last_offline_note >= BOT_VK_OFFLINE_REMIND_SEC:
                    last_offline_note = now
                    log.warning("пульс: ВК молчит уже %d мин — %s",
                                int((now - offline_since) / 60), exc)
                continue
            last_vk_ok = time.time()
            _touch_pulse(BOT_VK_PATH)
            if offline_since:
                log.info("пульс: ВК снова отвечает (молчал %d мин)",
                         int((last_vk_ok - offline_since) / 60))
                offline_since = 0
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.exception("heartbeat_sweeper: %s", exc)


async def build_sweeper():
    while True:
        try:
            await asyncio.sleep(5)
            done = await db.finish_buildings_due(int(time.time()))
            for vk_id, codes in done.items():
                await notify(vk_id, "🏗 Стройка завершена: {}".format(
                    ", ".join(BUILDING_BY_CODE.get(code, type("Building", (), {"title": code})()).title for code in codes)))
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.exception("build_sweeper: %s", exc)


async def training_sweeper():
    while True:
        try:
            await asyncio.sleep(5)
            # finish_trainings_due сам зачисляет войско в armies —
            # повторный add_army здесь УДВАИВАЛ найм (нанял 2 → прибавилось 4).
            for vk_id, slot, count in await db.finish_trainings_due(int(time.time())):
                await notify(vk_id, "⚔ Найм завершён: {} ×{}".format(ru_name(slot), count))
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.exception("training_sweeper: %s", exc)


async def research_sweeper():
    while True:
        try:
            await asyncio.sleep(5)
            for vk_id, code in await db.finish_researches_due(int(time.time())):
                await db.learn_science(vk_id, code)
                await notify(vk_id, "📜 Исследование завершено: {}".format(
                    SCIENCE_BY_CODE.get(code, type("S", (), {"title": code})()).title))
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.exception("research_sweeper: %s", exc)


async def keep_sweeper():
    """Доводит дела крепостей братчин: исследования и стройки.

    О том же деле может спросить и экран крепости (ленивая проверка):
    заявку забирает один из двух, поэтому ступень не поднимется дважды.
    """
    from game.keep import done_text, research_done_text

    while True:
        try:
            await asyncio.sleep(10)
            now = int(time.time())
            for clan_id, code in await db.finish_keep_researches_due(now):
                text = research_done_text(code)
                if text:
                    await notify_clan_members(clan_id, text)
            for clan_id, code, level in await db.finish_keep_builds_due(now):
                text = done_text(code, level)
                if text:
                    await notify_clan_members(clan_id, text)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.exception("keep_sweeper: %s", exc)


async def _bg_tick_player(vk_id: int) -> None:
    """Фоновый тик одного игрока (вызывается expedition_sweeper).

    Единый путь для всех пассивных игроков: награды поручений, выполненных
    в фоне (стройка/найм/исследование), доходят до игрока в известия «Вестей»
    даже без нового сообщения; завершённые экспедиции попадают в летопись.
    Вынесен в отдельную функцию, чтобы тесты гоняли ровно тот же код, что и
    фоновый задачник.
    """
    player = await db.get_player(vk_id)
    if not player:
        return
    fresh, ev = await tick.collect(_as_dict(player))
    if ev.get("builds"):
        # Фоновый тик тоже может забрать созревшую стройку раньше
        # build_sweeper — иначе уведомление «Стройка завершена» терялось.
        for code in ev["builds"]:
            await notify(vk_id, "🏗 Стройка завершена: {}".format(
                BUILDING_BY_CODE.get(code, type("B", (), {"title": code})()).title))
    if ev.get("research"):
        # Та же гонка с research_sweeper: тик забирает исследование из очереди
        # (наука уже выучена), поэтому уведомление шлём здесь же.
        for code in ev["research"]:
            await notify(vk_id, "📜 Исследование завершено: {}".format(
                SCIENCE_BY_CODE.get(code, type("S", (), {"title": code})()).title))
    if ev.get("quests"):
        nxt = quests.current_task(dict(fresh).get("quest_step") or 0)
        for q in ev["quests"]:
            reward_str = ", ".join("{} +{}".format(
                RES_TITLES.get(k, k), v) for k, v in q["reward"].items())
            text = "📜 Поручение выполнено: {}!\n🎁 Награда: {}".format(
                q["title"], reward_str)
            if nxt:
                text += "\n📋 Следующее: {}".format(nxt["title"])
            await db.add_notification(vk_id, text)
    if ev.get("banners"):
        for title in ev["banners"]:
            await db.add_notification(vk_id, "🏳 Получено знамя: «{}»!".format(title))
    if ev.get("heroes"):
        for title in ev["heroes"]:
            await db.add_notification(vk_id, "⚔ К тебе пришёл витязь: «{}»! Смотри раздел «витязи».".format(title))
    if ev.get("expedition"):
        _exp = ev["expedition"]
        # В уведомление идёт короткая весть (исход, добыча и потери), а полная
        # (с описанием находки и вышедшими лекарями) ложится в «Вести» — тем же
        # порядком, что у боёв: карточка в личку, разбор за кнопкой.
        from game.kurgans import format_report as kurgan_report
        await notify(vk_id, kurgan_report(_exp, brief=True), kind="expedition")
        _res = []
        if _exp.get("resources"):
            _res.append("добыча: " + ", ".join("{} +{}".format(
                {"wood": "дерево", "grain": "еда", "stone": "камень", "iron": "железо", "gold": "золото", "silver": "серебро"}.get(r, r), v)
                for r, v in _exp["resources"].items()))
        if _exp.get("silver"):
            _res.append("серебро +{}".format(_exp["silver"]))
        if _exp.get("artefact"):
            _res.append("артефакт")
        if _exp.get("losses"):
            _res.append("потери: " + ", ".join("{} −{}".format(
                ru_name(c), n) for c, n in _exp["losses"].items()))
        await db.add_history(vk_id, "expedition", "⛏",
                             "Экспедиция «{}»".format(_exp.get("title", "курган")),
                             "; ".join(_res) if _res else "курган пуст",
                             full=kurgan_report(_exp))


async def expedition_sweeper():
    while True:
        try:
            await asyncio.sleep(5)
            # Только игроки с чем-то незавершённым в фоне: так фоновый тик не
            # перебирает всю базу каждые 5 секунд при росте аудитории.
            for vk_id in await db.get_players_with_pending(int(time.time())):
                await _bg_tick_player(vk_id)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.exception("expedition_sweeper: %s", exc)


async def scout_sweeper():
    from screens.expeditions import build_scout_report
    while True:
        try:
            await asyncio.sleep(5)
            for vk_id, x, y in await db.finish_scouts_due(int(time.time())):
                # Птицы наносят локацию на карту дозора («Походы»).
                lx, ly = (x // 10) * 10, (y // 10) * 10
                await db.add_scouted_locations(vk_id, [(lx, ly)])
                report = await build_scout_report(vk_id, x, y)
                await notify(vk_id, report, kind="scout")
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.exception("scout_sweeper: %s", exc)


async def _patrol_kurgans(vk_id, locations, cx, cy) -> int:
    """Сколько курганов принесёт патруль: доля локаций 10×10 (0.13–0.25),
    потолок KURGAN_PATROL_MAX. Для 30×30 (49 локаций) это 6–12 курганов,
    а не 2–4 с каждой локации."""
    existing = await db.get_discoveries(vk_id)
    occupied = {(int(d["x"]), int(d["y"])) for d in existing}
    # Курган не может встать поверх объекта мира: владение, лагерь, чужой город.
    occupied.update(await db.get_occupied_world_cells())
    # Курганы у всех игроков общие: новый холм не встаёт на уже найденную
    # кем-то клетку. Два соседа могут прийти к одному кургану — кто первый,
    # тот и разграбил.
    occupied.update(await db.get_all_kurgan_cells())
    target = max(1, min(config.KURGAN_PATROL_MAX,
                        int(len(locations) * random.uniform(config.KURGAN_PATROL_MIN_RATE,
                                                            config.KURGAN_PATROL_MAX_RATE))))
    # Лимит активных курганов: генерируем только свободные слоты и
    # срезаем переполнение старых находок (на случай уже накопленного хвоста).
    slots = max(0, config.MAX_ACTIVE_KURGANS - len(existing))
    target = min(target, slots)
    found = 0
    loc_list = list(locations)
    for _ in range(target):
        lx, ly = random.choice(loc_list)
        for _attempt in range(20):
            nx = random.randint(lx, min(worldmap.SIZE - 1, lx + worldmap.LOCATION_SIZE - 1))
            ny = random.randint(ly, min(worldmap.SIZE - 1, ly + worldmap.LOCATION_SIZE - 1))
            if (nx, ny) not in occupied and (nx, ny) != (cx, cy) \
                    and not worldmap.is_special_cell(nx, ny):
                break
        else:
            continue
        await db.add_discovery(vk_id, nx, ny, random.choices([1, 2, 3], weights=[6, 3, 1])[0])
        occupied.add((nx, ny))
        found += 1
    await db.trim_discoveries(vk_id, config.MAX_ACTIVE_KURGANS)
    return found


async def _patrol_finds(vk_id, locations) -> tuple:
    """Случайные находки патруля: клад, припасы или старая ладья (максимум 3).

    Каждая локация 10×10 в охвате даёт шанс на находку — активная игра
    вознаграждается, даже если новых курганов не попалось. Серебра здесь нет
    (21.09): оно идёт только с соляных промыслов.

    Возвращает сами находки и то, что не влезло в амбары: об этом весть
    говорит сразу, а не только журнал.
    """
    finds = []
    left = {}

    def _keep(part):
        for r, v in (part or {}).items():
            left[r] = left.get(r, 0) + v

    for _lx, _ly in locations:
        if random.random() >= 0.30:
            continue
        roll = random.random()
        if roll < 0.50:
            gold = random.randint(80, 220)
            _keep(await db.apply_loot(vk_id, {"gold": gold}, kind="find",
                                      note="клад разбойников"))
            finds.append("🗺 Клад разбойников: {} +{}".format(RES_TITLES["gold"], gold))
        elif roll < 0.95:
            res = random.choice(["wood", "stone", "iron"])
            amt = random.randint(60, 160)
            find = {"wood": "Заросли кедра", "stone": "Каменная осыпь",
                    "iron": "Железная жила"}[res]
            _keep(await db.apply_loot(vk_id, {res: amt}, kind="find", note=find.lower()))
            finds.append("⛏ {}: {} +{}".format(find, RES_TITLES[res], amt))
        else:
            # Древняя ладья — редкая находка (5%): в обмелевшем корпусе берут
            # что покрепче — ржавые гвозди, якорь, оковку.
            iron = random.randint(30, 80)
            _keep(await db.apply_loot(vk_id, {"iron": iron}, kind="find",
                                      note="древняя ладья"))
            finds.append("🏺 Древняя ладья: {} +{}".format(RES_TITLES["iron"], iron))
        if len(finds) >= 3:
            break
    return finds, left


def _patrol_report(found: int, finds: list, left: dict) -> str:
    """Весть о разведке: курганы, находки и — отдельной строкой — полные амбары."""
    msg = ("🔍 Разведка завершена: найдено новых курганов: {}. "
           "Новые точки нанесены на карту.".format(found))
    if finds:
        msg += "\n🎁 Находки патруля:\n" + "\n".join("• " + f for f in finds)
    over = overflow_line(left)
    if over:
        msg += "\n" + over
    return msg


async def patrol_sweeper():
    while True:
        try:
            await asyncio.sleep(5)
            for vk_id, x, y in await db.finish_patrols_due(int(time.time())):
                levels = await db.get_levels(vk_id)
                radius = patrol_radius(levels.get("scout_guild", {}).get("level", 1))
                # Охват разбит на непересекающиеся локации 10×10:
                # каждая полностью исследованная локация даёт 2–4 кургана.
                x0 = max(0, x - radius)
                y0 = max(0, y - radius)
                x1 = min(worldmap.SIZE - 1, x + radius)
                y1 = min(worldmap.SIZE - 1, y + radius)
                locations = {
                    (lx, ly)
                    for lx in range(x0, x1 + 1, worldmap.LOCATION_SIZE)
                    for ly in range(y0, y1 + 1, worldmap.LOCATION_SIZE)
                }
                found = await _patrol_kurgans(vk_id, locations, x, y)
                finds, left = await _patrol_finds(vk_id, locations)
                # Патруль открывает тракты для дозора «Походов».
                await db.add_scouted_locations(vk_id, list(locations))
                await notify(vk_id, _patrol_report(found, finds, left))
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.exception("patrol_sweeper: %s", exc)


async def _return_road(march) -> tuple:
    """Дорога, которой обоз возвращался: от места добычи до своего города."""
    home = _as_dict(await db.get_player(march["vk_id"])) or {}
    hx = home.get("map_x") if home.get("map_x") is not None else march["x"]
    hy = home.get("map_y") if home.get("map_y") is not None else march["y"]
    return ((int(march["x"]), int(march["y"])), (int(hx), int(hy)))


async def _agent_name(vk_id) -> str:
    """Имя того, кто послал лазутчиков, — для «Двойного агента»."""
    who = _as_dict(await db.get_player(vk_id)) or {}
    return who.get("name") or "неизвестный"


async def spy_sweeper():
    """Лазутчики возвращаются: доклад о цели или гибель от Тайной службы."""
    while True:
        try:
            await asyncio.sleep(5)
            for vk_id, x, y in await db.finish_spy_missions_due(int(time.time())):
                camp = await db.get_camp_at(x, y)
                if camp:
                    # Шпионаж за лагерем ватаги: составная рать разбойников.
                    from game.raids import camp_army, camp_guards, camp_loot
                    guards = camp_army(camp["power"])
                    guard_lines = ["  • {}: {}".format(
                        UNIT_BY_CODE.get(s).title if UNIT_BY_CODE.get(s) else s, n)
                        for s, n in guards.items() if n]
                    lines = ["🕵 Лазутчики вернулись с ({},{}):".format(x, y),
                             "🔥 Лагерь ватаги! Охрана (~{} воинов):".format(camp_guards(camp["power"]))] \
                        + guard_lines
                    lines.append("Добыча при разорении: {} золота.".format(
                        camp_loot(camp["power"])["gold"]))
                    await notify(vk_id, "\n".join(lines))
                    continue
                keep = await db.get_keep_at(x, y)
                if keep:
                    # Крепость братчины — та же цель для лазутчиков, что чужой
                    # город: ступень, стена, кладовая и подмога (game/keep_war).
                    from game.keep_war import scout_lines
                    lines = ["🕵 Лазутчики вернулись с ({},{}):".format(x, y)]
                    lines += await scout_lines(vk_id, keep, detail=True)
                    await notify(vk_id, "\n".join(lines))
                    continue
                target = await db.get_city_at(x, y)
                if not target:
                    await notify(vk_id, "🕵 Лазутчики вернулись с ({},{}): там глушь — жилья нет.".format(x, y))
                    continue
                tlevels = await db.get_levels(target["vk_id"])
                learned = await db.get_sciences(target["vk_id"])
                from game.sciences import antispy_multiplier, spy_resistance
                spy_learned = await db.get_sciences(vk_id)
                anti = tlevels.get("antispy_guild", {}).get("level", 0)
                catch_chance = antispy_catch_chance(anti) * antispy_multiplier(learned) * spy_resistance(spy_learned)
                if anti and random.random() < catch_chance:
                    await notify(vk_id, "🕵 Лазутчики не вернулись с ({},{}): их перехватила Тайная служба противника.".format(x, y))
                    caught = "🗝 Твоя Тайная служба поймала чужих лазутчиков у ({},{}).".format(x, y)
                    if "dvoynoy_agent" in learned:
                        caught += "\n🎭 Двойной агент вызнал, чьи они: «{}».".format(
                            await _agent_name(vk_id))
                    await notify(target["vk_id"], caught)
                    continue
                army = await db.get_army(target["vk_id"])
                from game.estates import attack_power
                from game.raids import defense_power
                # Доклад лазутчиков всегда примерный — точных чисел не бывает
                # ни у кого (game/intel.py): точность даёт своя Гильдия
                # разведчиков и «Ясновидение», смущает — чужая Тайная служба.
                from game import intel
                spread = intel.spread_of(await intel.viewer_intel(vk_id),
                                         {"antispy": anti, "sciences": learned})
                # Жребий доклада один на час и на цель: иначе лазутчиков можно
                # было гонять на одну и ту же клетку и усреднить доклад до
                # точного счёта.
                spy_army, spy_total = intel.approx_army_lines(
                    army, spread, rng=intel.report_rng("spy", x, y))
                atk = attack_power(spy_army, learned)
                defense = defense_power(spy_army, tlevels.get("chastokol", {}).get("level", 0), learned=learned)
                # Донесение лазутчиков — живой оценкой: «около тысячи всадников»
                # (см. game/intel.living_units), а не числом до воина.
                unit_lines = ["  • {}".format(line)
                              for line in intel.living_units(spy_army, spread)]
                granaries = city_storage_cap(tlevels, learned)
                town_level = tlevels.get("gorodishe", {}).get("level", 0)
                lines = ["🕵 Лазутчики вернулись с ({},{}):".format(x, y),
                         "🏰 «{}» — {}: {}".format(target["city_name"] or "Городище",
                                                    target["name"], target["nation"]),
                         "🏛 Городище: ур. {}".format(town_level),
                         "⚔ Войско по родам:",
                         *unit_lines]
                # Удар и оборона — тем же примерным войском и теми же словами:
                # числа до единицы о чужом городе не называет ни один доклад
                # (game/intel.py), даже оплаченный лазутчиками.
                total = intel.living_total(spy_total, spread)
                if total:
                    lines.append("⚔ Всего: {} — удар {}, оборона {}".format(
                        total, intel.living_number(atk, spread),
                        intel.living_number(defense, spread)))
                else:
                    lines.append("⚔ Войска не видно — город почти беззащитен")
                lines += ["  {}".format(intel.intel_phrase(spread).capitalize()),
                          "🌾 Амбары: {}".format(granaries)]
                if anti:
                    lines.append("🗝 Тайная служба противника (ур. {}) путает след: доклад грубее.".format(anti))
                await notify(vk_id, "\n".join(lines))
                # «Двойной агент»: даже удачная вылазка не остаётся тайной —
                # хозяин города узнаёт, чьи лазутчики снимали его стены.
                if "dvoynoy_agent" in learned:
                    await notify(target["vk_id"],
                                 "👁 Тебя разведали: лазутчики «{}» снимали твой город.".format(
                                     await _agent_name(vk_id)))
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.exception("spy_sweeper: %s", exc)


async def wild_estate_sweeper():
    """Дикие владения — общие объекты карты, как курганы и лагеря.

    Держит численность у бюджета: когда старые владения истекают или их
    захватывают, на карте появляются новые.
    """
    while True:
        try:
            await asyncio.sleep(300)
            await _replenish_wild_estates()
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.exception("wild_estate_sweeper: %s", exc)


async def _replenish_wild_estates():
    """Добирает дикие владения до бюджета: не более трёх в локации 10×10,
    не на занятые клетки (города, лагеря, владения), варницы — редко (≤ 5)."""
    from game.estates import ESTATE_TYPES, SILVER_ESTATE_CAP

    budget = getattr(db, "WILD_ESTATE_BUDGET", 100) or 100
    now = int(time.time())
    await db.cleanup_estate_location_overflow()
    missing = budget - await db.count_wild_estates(now)
    if missing <= 0:
        return
    occupied = set()
    occupied.update(tuple(v) for v in (await db.get_all_city_coords()).values())
    occupied.update((c["x"], c["y"]) for c in await db.get_camps())
    common = [e for e in ESTATE_TYPES if e.resource != "silver"]
    silver_types = [e for e in ESTATE_TYPES if e.resource == "silver"]
    # Варниц в мире всего пять — и занятые тоже считаются: промысел должен
    # оставаться редкостью, за которую дерутся, а не размножаться с каждым захватом.
    silver_now = await db.count_silver_estates(now)
    silver_cap = SILVER_ESTATE_CAP
    silver_here = 0
    spawned = 0
    attempts = 0
    while spawned < missing and attempts < 200:
        attempts += 1
        lx = random.randrange(0, worldmap.SIZE, worldmap.LOCATION_SIZE)
        ly = random.randrange(0, worldmap.SIZE, worldmap.LOCATION_SIZE)
        x = random.randint(lx, min(worldmap.SIZE - 1, lx + worldmap.LOCATION_SIZE - 1))
        y = random.randint(ly, min(worldmap.SIZE - 1, ly + worldmap.LOCATION_SIZE - 1))
        if (x, y) in occupied or worldmap.is_special_cell(x, y):
            continue
        is_silver = (silver_now + silver_here < silver_cap) and random.random() < 0.04
        estate_type = random.choice(silver_types) if is_silver else random.choice(common)
        tier = random.choices([1, 2, 3], weights=[5, 3, 1])[0]
        expires_at = now + random.randint(7, 30) * 86400
        eid = await db.create_wild_estate(x, y, estate_type.code, tier, expires_at)
        if eid:
            occupied.add((x, y))
            if is_silver:
                silver_here += 1
            spawned += 1
    if spawned:
        log.info("wild estates replenished: +%d, active: %d", spawned, await db.count_wild_estates(now))


async def estate_expiry_sweeper():
    while True:
        try:
            await asyncio.sleep(30)
            expired = await db.expire_estates(int(time.time()))
            for item in expired:
                # Гарнизон уже возвращён той же транзакцией, что удалила владение.
                await notify(item["vk_id"], "🏞 Владение ({}, {}) истекло; гарнизон вернулся домой.".format(item["x"], item["y"]))
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.exception("estate_expiry_sweeper: %s", exc)


async def _process_march(march) -> None:
    """Разрешает один поход; при сбое рать возвращается домой целиком.

    Строка похода уже забрана из БД (finish_marches_due), поэтому любой сбой
    здесь раньше терял войско навсегда. Теперь исключение отдаёт рать домой
    и сообщает игроку — поход не разрешён, но воины не пропадают.
    """
    try:
        if march.get("kind") == "reinforce":
            await station_garrison(march)
        elif march.get("kind") == "estate_garrison":
            estate = await db.get_estate_at(march["x"], march["y"])
            if estate and estate.get("vk_id") == march["vk_id"]:
                gid = await db.add_garrison(march["vk_id"], march["x"], march["y"], march["army"])
                # Витязи, уехавшие с гарнизоном, перепривязываются на него.
                march_ref = "march:{}".format(march.get("id")) if march.get("id") else None
                if march_ref:
                    codes = await db.release_heroes_by_ref(march["vk_id"], march_ref)
                    if codes:
                        await db.bind_heroes(march["vk_id"], "garrison:{}".format(gid), codes)
            else:
                for slot, count in march["army"].items():
                    await db.add_army(march["vk_id"], slot, count)
        elif march.get("kind") == "meet":
            # Встречная рать дошла до точки: если враг рядом — бой, иначе домой.
            from game.meet import resolve_meet_arrival
            await resolve_meet_arrival(march)
        elif march.get("kind") == "rally":
            # Рать дошла до точки ратного сбора: входит в дружину.
            from game.resolve import handle_rally_arrival
            await handle_rally_arrival(march)
        elif march.get("kind") == "campaign":
            # Рать дошла до крепости братчины: встаёт в дружину общего похода.
            from game.campaign import handle_gather_arrival
            await handle_gather_arrival(march)
        elif march.get("kind") == "campaign_out":
            # Доля дружины дошла до цели общего похода: она становится обычным
            # ратным сбором у цели, и дальше её ведёт уже он.
            from game.resolve import handle_rally_arrival
            await handle_rally_arrival(march)
        elif march.get("kind") == "estate_capture":
            await handle_estate_capture_arrival(march)
        elif march.get("kind") in ("return", "caravan_return"):
            for slot, count in march["army"].items():
                if count:
                    await db.add_army(march["vk_id"], slot, count)
            caravan = march.get("kind") == "caravan_return"
            head = ("📦 Обоз вернулся из каравана" if caravan
                    else "🏠 Рать вернулась из похода")
            text = ("{} ({};{}): ".format(head, march["x"], march["y"]) +
                    (", ".join("{} ×{}".format(UNIT_BY_CODE[c].title if UNIT_BY_CODE.get(c) else c, n)
                               for c, n in march["army"].items() if n) or "войска не было"))
            # Добыча едет с обозом: начисляется только здесь, по возвращении.
            loot = {r: v for r, v in (march.get("loot") or {}).items() if v}
            if loot:
                # Пошлина «Мыто»: чужая добыча, что шла мимо владений, платит
                # хозяину земли — рейдер везёт домой меньше (game/customs.py).
                from game import customs
                loot, duties = await customs.collect(
                    march["vk_id"], await _return_road(march), loot)
                tithe, left = await db.apply_robbery_loot(
                    march["vk_id"], loot, kind="loot",
                    note=("остаток из каравана на ({}, {})" if caravan
                          else "обоз из похода на ({}, {})").format(march["x"], march["y"])
                ) if loot else ({}, {})
                if loot:
                    text += "\n📦 Обоз сдал на склад: " + ", ".join(
                        "{} +{}".format(RES_TITLES.get(r, r), v) for r, v in loot.items())
                over = overflow_line(left)
                if over:
                    text += "\n" + over
                if tithe:
                    text += "\n💰 В казну братчины: " + ", ".join(
                        "{} ×{}".format(RES_TITLES.get(r, r), v) for r, v in tithe.items())
                for owner, part in duties.items():
                    got, kept = await db.apply_robbery_loot(owner, part, kind="customs",
                                                           note="мыто с чужого обоза")
                    words = "🛃 Мыто с чужого обоза: рать шла мимо твоих " \
                            "земель — в казну {}.{}".format(
                                ", ".join("{} +{}".format(RES_TITLES.get(r, r), v)
                                          for r, v in part.items()),
                                "\n💰 В казну братчины: " + ", ".join(
                                    "{} ×{}".format(RES_TITLES.get(r, r), v)
                                    for r, v in got.items()) if got else "")
                    over = overflow_line(kept)
                    if over:
                        words += "\n" + over
                    await notify(owner, words)
            await notify(march["vk_id"], text)
        else:
            await resolve_march(march)
    except Exception as exc:
        log.exception("march_sweeper: %s", exc)
        for slot, count in (march.get("army") or {}).items():
            if count:
                await db.add_army(march["vk_id"], slot, count)
        await notify(march["vk_id"], "⚔ Поход прервался из-за сбоя — рать вернулась домой.")
        # Витязи, ушедшие с сорвавшимся походом, освобождаются (без ранения:
        # исход боя неизвестен — рать просто вернулась).
        march_ref = "march:{}".format(march.get("id")) if march.get("id") else None
        if march_ref:
            await db.release_heroes_by_ref(march["vk_id"], march_ref)


async def heroes_sweeper():
    """Страховка витязей: раз в 5 минут освобождает тех, чья ссылка исчезла.

    Витязь привязан к походу/сбору/гарнизону. Если записи больше нет
    (краш, сброс), герой освобождается — он не может «застрять» в пути.
    """
    while True:
        try:
            await asyncio.sleep(300)
            freed = await db.release_heroes_stale()
            if freed:
                log.info("heroes_sweeper: освобождено витязей: %s", freed)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.exception("heroes_sweeper: %s", exc)


async def march_sweeper():
    while True:
        try:
            await asyncio.sleep(5)
            for march in await db.finish_marches_due(int(time.time())):
                await _process_march(march)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.exception("march_sweeper: %s", exc)


async def _resolve_arch_rally(rally):
    """Дружина дошла до Архикургана: общий штурм орды всей братчиной."""
    from dataclasses import asdict
    from game.archkurgan import (
        ARCHKURGAN_X, ARCHKURGAN_Y, ArchkurganState, apply_horde_losses,
        arch_attack_power, archkurgan_banner_winner, archkurgan_fall_rewards,
        archkurgan_loot, mark_fallen, resolve_archkurgan_battle, split_pool,
        split_rally_losses,
    )
    from game.artefacts import ARTEFACT_BY_CODE, artefact_bonuses
    from game.banners import banner_effects
    from game.buildings import volkhvy_buffs
    from game.messaging import notify, notify_clan_members
    from game.resolve import _schedule_returns

    contribs = rally["contributions"]
    now = time.time()
    raw = await db.get_arch_kurgan_state()
    state = ArchkurganState(**raw) if raw else ArchkurganState()

    # Орды нет или она в покое — дружина возвращается домой.
    if not state.alive or not state.spawn_time or now < (state.grace_end or 0):
        await _schedule_returns([(c["vk"], dict(c["army"])) for c in contribs],
                                ARCHKURGAN_X, ARCHKURGAN_Y)
        await notify_clan_members(rally["clan_id"],
                                  "🏳 Ратный сбор против Архикургана распущен — орды нет или она в покое. Войско возвращается домой.")
        return

    combined = {}
    for c in contribs:
        for slot, cnt in c["army"].items():
            combined[slot] = combined.get(slot, 0) + cnt
    if not combined:
        await _schedule_returns([(c["vk"], dict(c["army"])) for c in contribs],
                                ARCHKURGAN_X, ARCHKURGAN_Y)
        await notify_clan_members(rally["clan_id"],
                                  "🏳 Ратный сбор против Архикургана распущен — некому драться. Войско возвращается домой.")
        return

    # Сила общего войска: науки всех участников, реликвии/знамёна инициатора.
    init = int(rally["initiator"])
    learned = set()
    for c in contribs:
        learned |= await db.get_sciences(c["vk"])
    arts = artefact_bonuses(await db.get_artefacts(init))
    banners = banner_effects(await db.get_banners(init))
    levels = await db.get_levels(init)
    vol = volkhvy_buffs(levels.get("dvor_volkhvov", {}).get("level", 0))
    # Единый расчёт удара по орде: жрецы дружины благословляют её так же, как
    # одиночную рать (см. game.archkurgan.arch_attack_power).
    my_power = arch_attack_power(combined, learned, artefact_attack=arts["attack"],
                                 banner_attack=banners["attack"], vol=vol)

    report = resolve_archkurgan_battle(state, combined, my_power)

    # Урон орде (реально истреблённые воины) и запись вклада каждого участника.
    prev_horde = sum((state.remaining_army or {}).values())
    state.remaining_army = apply_horde_losses(state.remaining_army or {}, report["losses_d"])
    dealt = max(0, prev_horde - sum(state.remaining_army.values()))
    state.player_damage = state.player_damage or {}
    shares = [(c["vk"], sum(c["army"].values())) for c in contribs]
    total_units = sum(s for _, s in shares) or 1
    left_dmg = dealt
    for i, (vk, share) in enumerate(shares):
        part = left_dmg if i == len(shares) - 1 else int(dealt * share / total_units)
        left_dmg -= part
        state.player_damage[str(vk)] = state.player_damage.get(str(vk), 0) + part

    # Потери рати: каждый род делим между теми, кто его вёл, пропорционально
    # вкладу и ровно в объёме потерь (раньше каждый участник терял минимум
    # одного бойца, и при малых потерях отчёт расходился с базой). Списание —
    # общим помощником, чтобы опись сошлась с потерями отчёта.
    share_losses = split_rally_losses([c["army"] for c in contribs], report["losses_a"])
    await outcome.apply_battle_outcome(contingents=[
        {"vk": c["vk"], "army": c["army"], "losses": slot_losses}
        for c, slot_losses in zip(contribs, share_losses)])

    slain = report["won"] and sum(state.remaining_army.values()) <= 0
    rewards = []
    banner_granted = None
    banner_winner = None
    pool_shares = {}
    if slain:
        mark_fallen(state, now)
        rewards = archkurgan_fall_rewards(state)
        for pid, _d, silver, art in rewards:
            await db.apply_robbery_loot(pid, {"silver": silver}, kind="archkurgan",
                                        note="орда пала — награда")
            await db.add_artefact(pid, art, 1)
        # Знамя Орды — не братчине, а воину: его берёт тот, кто нанёс орде
        # наибольший урон за всю её жизнь.
        banner_winner = archkurgan_banner_winner(state)
        if banner_winner and await db.grant_banner(banner_winner, "ordy"):
            banner_granted = "Знамя Орды"
        # Сокровищница орды делится поровну между всеми, кто пришёл на её
        # последний удар: смысл в том, чтобы брать с собой новичков.
        pool_shares = split_pool(state.pool or {}, [c["vk"] for c in contribs])
        state.pool = {}

    # Общий удар ставит кулдаун всем участникам, как одиночный штурм.
    for c in contribs:
        state.player_attack_cd[str(c["vk"])] = now
    await db.set_arch_kurgan_state(asdict(state))

    # Добыча по долям войска; 10% каждой доли — в казну братчины.
    total_tithe = {}
    loot = {}
    # Кому амбары не приняли долю — отчёт называет по имени: весть читает вся
    # дружина, и безымянное «не уместилось» выглядело бы общей бедой.
    overflow_by = {}
    if report["won"]:
        loot = archkurgan_loot(state)
        for res, amount in loot.items():
            remaining = amount
            for i, (vk, share) in enumerate(shares):
                part = remaining if i == len(shares) - 1 else int(amount * share / total_units)
                remaining -= part
                if part > 0:
                    t, kept = await db.apply_robbery_loot(vk, {res: part}, kind="archkurgan",
                                                          note="добыча из Архикургана")
                    for r, v in t.items():
                        total_tithe[r] = total_tithe.get(r, 0) + v
                    for r, v in (kept or {}).items():
                        mine = overflow_by.setdefault(vk, {})
                        mine[r] = mine.get(r, 0) + v
    # Сокровищница орды — сверх обычной добычи, равными долями на всю дружину.
    pool_over = {}
    for pid, share in pool_shares.items():
        if share:
            t, kept = await db.apply_robbery_loot(pid, share, kind="archkurgan",
                                                  note="сокровищница Архикургана")
            for r, v in t.items():
                total_tithe[r] = total_tithe.get(r, 0) + v
            for r, v in (kept or {}).items():
                mine = pool_over.setdefault(pid, {})
                mine[r] = mine.get(r, 0) + v

    # Выжившие возвращаются домой.
    await _schedule_returns([(c["vk"], dict(c["army"])) for c in contribs],
                            ARCHKURGAN_X, ARCHKURGAN_Y)

    # Отчёт.
    # Карточка боя — тот же экран, что и у остальных сражений (см. battle_card),
    # а рядом то, что есть только у орды: сколько её осталось и что досталось
    # дружине. Подробный разбор — за кнопкой «Разбор боя» в «Вестях».
    from game.battle import battle_card
    lines = ["💀 Ратный сбор против Архикургана — ({};{})".format(ARCHKURGAN_X, ARCHKURGAN_Y),
             battle_card(report, True, "Архикурган", "орда")]
    if report["won"]:
        lines.append("  👹 Орды осталось: {} воинов".format(sum(state.remaining_army.values())))
        if loot:
            lines.append("  📦 Добыча сдана на склад: {}".format(", ".join(
                "{} +{}".format(RES_TITLES.get(r, r), v) for r, v in loot.items())))
        if total_tithe:
            lines.append("  💰 В казну братчины: {}".format(", ".join(
                "{} ×{}".format(RES_TITLES.get(r, r), v) for r, v in total_tithe.items())))
        for pid, ov in overflow_by.items():
            who = _as_dict(await db.get_player(pid)) or {}
            lines.append("  " + overflow_line(ov, who.get("name") or "воина"))
    if slain:
        lines.append("🏴 Архикурган ПАЛ! Орда рассеяна по степям — до её возрождения.")
    if banner_granted:
        who = _as_dict(await db.get_player(banner_winner)) or {}
        lines.append("🏳 Знамя Орды досталось {} — наибольший урон орде! (+10% к атаке)".format(
            who.get("name") or "воину"))
    if pool_shares:
        lines.append("💰 Сокровищница орды разделена между дружиной:")
        for pid, share in pool_shares.items():
            if not share:
                continue
            who = _as_dict(await db.get_player(pid)) or {}
            lines.append("  💰 {} — {}".format(
                who.get("name") or "Воин",
                ", ".join("{} +{}".format(RES_TITLES.get(r, r), v) for r, v in share.items())))
    if slain and rewards:
        medals = ["🥇", "🥈", "🥉"]
        lines.append("")
        lines.append("🏆 Награды за урон орде (топ-{}):".format(len(rewards)))
        for i, (pid, d, silver, art) in enumerate(rewards):
            who = _as_dict(await db.get_player(pid))
            name = (who or {}).get("name") or "Воин"
            art_title = ARTEFACT_BY_CODE[art].title if art in ARTEFACT_BY_CODE else art
            lines.append("{} {} — {} урона: {} серебра и «{}»".format(
                medals[i], name, d, silver, art_title))
    full = "\n".join(lines)
    result = "; ".join("{} -{}".format(
        UNIT_BY_CODE[c].title if UNIT_BY_CODE.get(c) else c, n)
        for c, n in report["losses_a"].items())
    entry_id = await db.add_history(init, "rally", "💀",
                                    "Ратный сбор на Архикурган — {}".format(
                                        "победа" if report["won"] else "поражение"),
                                    result, full=full)
    await notify_clan_members(rally["clan_id"],
                              "⚔ Ратный сбор ударил по Архикургану!\n{}".format(full))
    # Награды — отдельным видом уведомлений, чтобы их не съел лимит
    # после только что отправленного отчёта братчине.
    for pid, d, silver, art in rewards:
        art_title = ARTEFACT_BY_CODE[art].title if art in ARTEFACT_BY_CODE else art
        await notify(pid,
                     "🏆 Архикурган ПАЛ! Ты вошёл в топ-{} по урону орде ({} воинов).\n"
                     "🎁 Награда: {} серебра и артефакт «{}».".format(
                         len(rewards), d, silver, art_title),
                     kind="arch_reward")
    # Своя доля сокровищницы — отдельной вестью каждому, кто бил орду.
    for pid, share in pool_shares.items():
        if not share:
            continue
        words = "💰 Архикурган пал — сокровищница орды твоя доля:\n{}".format(
            ", ".join("{} +{}".format(RES_TITLES.get(r, r), v)
                      for r, v in share.items()))
        over = overflow_line(pool_over.get(pid) or {})
        if over:
            words += "\n" + over
        await notify(pid, words, kind="arch_pool")


async def _refund_rally(rally) -> None:
    """Возвращает вклады ратного сбора их владельцам (при сбое разрешения)."""
    for c in rally["contributions"]:
        for slot, cnt in (c.get("army") or {}).items():
            if cnt:
                await db.add_army(c["vk"], slot, cnt)


async def rally_sweeper():
    while True:
        try:
            await asyncio.sleep(5)
            for rally in await db.pop_due_rallies(int(time.time())):
                try:
                    await resolve_rally(rally)
                except Exception as exc:
                    log.exception("resolve_rally: %s", exc)
                    # Сбор уже снят с очереди — без возврата вклады пропали бы.
                    await _refund_rally(rally)
                    await notify_clan_members(rally["clan_id"],
                                              "🏳 Ратный сбор распущен из-за сбоя — войско возвращается домой.")
            for rally in await db.pop_due_arch_rallies(int(time.time())):
                try:
                    await _resolve_arch_rally(rally)
                except Exception as exc:
                    log.exception("_resolve_arch_rally: %s", exc)
                    await _refund_rally(rally)
                    await notify_clan_members(rally["clan_id"],
                                              "🏳 Сбор на Архикурган распущен из-за сбоя — войско возвращается домой.")
            for campaign in await db.pop_due_campaigns(int(time.time())):
                # Срок сбора у крепости вышел: дружина выступает к цели. Дальше
                # поход ведёт ратный сбор у цели (game/campaign).
                try:
                    from game.campaign import strike

                    await strike(campaign)
                except Exception as exc:
                    log.exception("campaign strike: %s", exc)
                    await _refund_rally(campaign)
                    await notify_clan_members(campaign["clan_id"],
                                              "🏳 Общий поход распущен из-за сбоя — войско возвращается домой.")
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.exception("rally_sweeper: %s", exc)


async def _deliver_caravan(item) -> None:
    """Дань игроку: доставляем что влезет, остаток возвращается отправителю.

    Амбары получателя могут быть полны — тогда добро не пропадает, а едет
    назад, и оба узнают, сколько дошло: раньше письмо «караван доставлен»
    получал только отправитель, без чисел и без имени получателя, а получатель
    не знал о караване вовсе.
    """
    vk_from = int(item["vk_from"])
    res = {r: v for r, v in (item.get("res") or {}).items() if v}
    if not res:
        return
    target = await db.get_city_at(int(item["x"]), int(item["y"]))
    if not target:
        await db.apply_loot(vk_from, res, kind="caravan",
                            note="города нет — добро вернулось")
        await notify(vk_from, "🐎 Города, куда шёл караван, больше нет — "
                              "добро вернулось на склад.")
        return
    sender = await db.get_player(vk_from)
    from_city = (dict(sender).get("city_name") if sender else None) or "сосед"
    city = target["city_name"] or "город"
    left = await db.apply_loot(target["vk_id"], res, kind="caravan",
                               note="караван из «{}»".format(from_city))
    came = {r: v - left.get(r, 0) for r, v in res.items() if v - left.get(r, 0) > 0}
    # Получателю — одно письмо на караван: сколько дошло и сколько не влезло.
    got_words = []
    if came:
        got_words.append("🐎 Караван из «{}» прибыл: {}.".format(from_city, res_text(came)))
    if left:
        got_words.append("📦 Амбары полны — {} от «{}» не уместилось и уехало назад."
                         .format(res_text(left), from_city))
    if got_words:
        await notify(target["vk_id"], "\n".join(got_words))
    if left:
        back = await db.apply_loot(vk_from, left, kind="caravan",
                                   note="не уместилось в «{}»".format(city))
        words = ("🐎 Караван дошёл до «{}»: {}.".format(city, res_text(came)) if came
                 else "🐎 Амбары «{}» полны — караван вернулся домой: {}."
                 .format(city, res_text(left)))
        if came:
            words += "\nНе уместилось и вернулось на склад: {}.".format(res_text(left))
        if back:
            words += "\nУже и у тебя не уместилось, пропало: {}.".format(res_text(back))
        await notify(vk_from, words)
    elif came:
        await notify(vk_from, "🐎 Караван дошёл до «{}»: {}.".format(city, res_text(came)))


async def _escort_home(item) -> None:
    """Обоз и охрана возвращаются домой обратным маршем.

    Груз они уже сдали (или часть его вернулась отправителю), а сами всё ещё
    в поле: караван идёт как поход, поэтому отряд возвращается своим ходом,
    а не оказывается дома вместе с вестью.
    """
    army = {s: c for s, c in (item.get("army") or {}).items() if c}
    if not army:
        return
    from game.resolve import _schedule_returns
    await _schedule_returns([(int(item["vk_from"]), army)],
                            int(item["x"]), int(item["y"]), kind="caravan_return")


async def _deliver_transfer(item) -> None:
    """Доставляет один караван; при сбое груз и войско возвращаются."""
    try:
        if item.get("kind") == "keep_gift":
            # Дар братчине: добро уходит в казну крепости, куда шёл караван.
            from game.keep_war import deliver_gift
            await deliver_gift(item)
            await _escort_home(item)
        elif item.get("kind") == "market":
            # Доставка покупки с рынка: товар и обоз с охраной вернулись.
            left = await db.apply_loot(item["vk_from"], item["res"], kind="market",
                                       note="обоз с покупкой прибыл")
            for slot, count in (item.get("army") or {}).items():
                if count:
                    await db.add_army(item["vk_from"], slot, count)
            words = "🛒 Обоз с покупкой прибыл — товар сдан на склад: {}.".format(
                res_text(item["res"]))
            if left:
                words += "\nВ амбары не влезло и пропало: {}.".format(res_text(left))
            await notify(item["vk_from"], words)
        else:
            await _deliver_caravan(item)
            await _escort_home(item)
    except Exception as exc:
        log.exception("transfer_sweeper: %s", exc)
        # Караван уже снят с доставки — возвращаем отправителю всё, что везли.
        for slot, count in (item.get("army") or {}).items():
            if count:
                await db.add_army(item["vk_from"], slot, count)
        try:
            await db.apply_loot(item["vk_from"], item["res"], kind="caravan",
                                note="караван прервался — груз вернулся")
        except Exception:
            log.exception("transfer refund failed")
        await notify(item["vk_from"], "🐎 Караван прервался из-за сбоя — груз и войско возвращены.")


async def transfer_sweeper():
    while True:
        try:
            await asyncio.sleep(10)
            for item in await db.finish_transfers_due(int(time.time())):
                await _deliver_transfer(item)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.exception("transfer_sweeper: %s", exc)


async def _camp_raid(ox: int, oy: int, now: int):
    """Ватага из лагеря (ox,oy): выбирает случайный город в радиусе
    и возвращает параметры похода (vk_id, power, arrive_at, ox, oy)
    или None, если в радиусе никого нет."""
    from game import raids as raid_mod
    from game.raids import raid_candidates as _raid_candidates
    candidates = await _raid_candidates(ox, oy)
    if not candidates:
        return None
    vk_id, player = random.choice(candidates)
    levels = await db.get_levels(vk_id)
    total = sum(d.get("level", 0) for d in levels.values())
    power = raid_mod.roll_raid_power(total)
    arrive_at = now + worldmap.travel_seconds(
        ox, oy, player["map_x"], player["map_y"],
        raid_mod.TRAVEL_BASE, raid_mod.TRAVEL_PER_DIST)
    return (vk_id, power, arrive_at, ox, oy)


async def _raid_tick():
    """Один проход набегов: лагеря ватаг (спавн и набеги) + созревшие."""
    from game import raids as raid_mod
    from game.raids import raid_candidates as _raid_candidates
    # Новые лагеря: не больше MAX_CAMPS и только там, где есть города в радиусе.
    if (await db.camps_count()) < raid_mod.MAX_CAMPS and random.random() < raid_mod.RAID_SPAWN_CHANCE_PER_CHECK:
        # Лагерь не должен встать на особую клетку (Архикурган, угол карты)
        # или поверх города/владения/другого лагеря.
        for _attempt in range(30):
            ox, oy = random.randint(0, worldmap.SIZE - 1), random.randint(0, worldmap.SIZE - 1)
            if worldmap.is_special_cell(ox, oy):
                continue
            if await db.get_city_at(ox, oy) or await db.get_camp_at(ox, oy) \
                    or await db.get_estate_at(ox, oy):
                continue
            candidates = await _raid_candidates(ox, oy)
            if candidates:
                totals = [sum(d.get("level", 0) for d in (await db.get_levels(vk)).values())
                          for vk, _ in candidates]
                await db.spawn_camp(ox, oy, raid_mod.roll_raid_power(max(totals)))
                break
    # Набеги из живых лагерей: гуще население вокруг лагеря — тем чаще он грабит.
    # Дневной лимит: не больше WATAGA_RAID_MAX_PER_DAY набегов на одного игрока.
    for camp in await db.get_camps():
        density = len(await _raid_candidates(camp["x"], camp["y"]))
        if random.random() < raid_mod.camp_raid_chance(density):
            raid = await _camp_raid(camp["x"], camp["y"], int(time.time()))
            if raid:
                vk_id = raid[0]
                if await db.count_recent_wataga_raids(vk_id, 24 * 3600) >= config.WATAGA_RAID_MAX_PER_DAY:
                    continue
                await db.log_raid(vk_id, 0, camp["x"], camp["y"])
                await db.schedule_raid(*raid)
                target_p = await db.get_player(vk_id)
                eta = fmt_duration(max(0, raid[2] - int(time.time())))
                await notify(
                    vk_id,
                    "🔥 Ватага из лагеря ({},{}) выступила на «{}»! "
                    "Сила ~{}. Прибудет через {}. Разорить лагерь: «разорить лагерь {} {}».".format(
                        camp["x"], camp["y"], target_p["city_name"] if target_p else "город",
                        raid[1], eta, camp["x"], camp["y"]),
                    kind="raid",
                )
    # Созревшие набеги: оборона города против ватаги.
    for _rid, vk_id, power in await db.pop_due_raids(int(time.time())):
        player = await db.get_player(vk_id)
        if not player:
            continue
        levels = await db.get_levels(vk_id)
        army = await db.get_army(vk_id)
        learned = await db.get_sciences(vk_id)
        from game.artefacts import artefact_bonuses as _art_bonus
        _d_art = _art_bonus(await db.get_artefacts(vk_id))
        from game.buildings import volkhvy_buffs as _volkhvy
        _lv = await db.get_levels(vk_id)
        _v = _volkhvy(_lv.get("dvor_volkhvov", {}).get("level", 0))
        # Именные витязи дома усиливают оборону города (в том числе от ватаг).
        from game import heroes as hero_mod
        home_heroes = [h for h in await db.get_heroes(vk_id)
                       if h["state"] == "home" and not h["dead"]
                       and not ((h.get("wounded_until") or 0) > int(time.time()))]
        defense = raid_mod.defense_power(
            army,
            levels.get("chastokol", {}).get("level", 0),
            learned=learned,
            artefact_defense=_d_art["defense"],
            banner_defense=__import__("game.banners", fromlist=["banner_effects"]).banner_effects(await db.get_banners(vk_id))["defense"],
            hero_mult=hero_mod.defense_mult(home_heroes),
        )
        defense = (defense + _v["armor"] * max(0, sum(army.values()))) * (1 + _v["health"])
        report = raid_mod.resolve_raid(power, defense)
        # Оборона города — полноценный бой для витязей: победа даёт подвиги
        # и лечение, поражение ранит витязей, чьи роды были в армии.
        from game.resolve import _heroes_outcome_home as _heroes_defeat
        _raid_won = bool(report.get("won"))
        # Подвиги витязей и родов идут своим порядком (`_note_battle_deeds`
        # внутри): победа в обороне города от ватаги считается. А в счёт
        # побед над соседями набег ватаги не входит — ватага не сосед, и
        # условие «50 побед над соседями» должно означать ровно это.
        await _heroes_defeat(vk_id, army, _raid_won)
        fresh = await db.apply_raid_result(vk_id, report)
        # Короткая весть в личку, полная — в «Вести»: как у боёв.
        await notify(vk_id, raid_mod.format_raid(report, player["city_name"], brief=True))
        _v = "отбит" if report["won"] else "разграблен"
        _res = "ватага {} против обороны {}".format(ceil(report["raid_power"]), ceil(report["defense"]))
        _losts = report.get("losses") or {}
        if _losts:
            _res += "; потери: " + ", ".join(
                "{} −{}".format(ru_name(c), n) for c, n in _losts.items())
        await db.add_history(vk_id, "raid", "🔥",
                             "Набег ватаги на «{}» — {}".format(player["city_name"], _v),
                             _res, full=raid_mod.format_raid(report, player["city_name"]))
        if fresh.get("lost_estate"):
            await notify(vk_id, "🏞 Ватага разорила одно из твоих внешних владений.")


async def raid_sweeper():
    from game import raids as raid_mod
    while True:
        try:
            await asyncio.sleep(raid_mod.RAID_CHECK_INTERVAL_SEC)
            await _raid_tick()
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.exception("raid_sweeper: %s", exc)


BACKUP_DIR = Path("data/backups")
BACKUP_HOUR = 4  # локальное время суток, когда делается ежедневный снимок
BACKUP_KEEP = 30  # храним месяц ежедневных бэкапов


def _backup_due(now: time.struct_time, has_today: bool, first_run: bool) -> bool:
    """Нужен ли бэкап в этот проход.

    Раз в сутки: ежедневный снимок в BACKUP_HOUR (первые 15 минут часа).
    При старте бота — сразу, если за сегодня ещё не бэкапили, чтобы после
    каждого перезапуска был свежий снимок.
    """
    if has_today:
        return False
    if first_run:
        return True
    return now.tm_hour == BACKUP_HOUR and now.tm_min < 15


def _prune_backups(path: Path, keep: int = BACKUP_KEEP) -> None:
    """Удаляет старые бэкапы, оставляя последние keep."""
    backups = sorted(path.glob("game_*.db"))
    for old in backups[:-keep]:
        old.unlink(missing_ok=True)


async def backup_sweeper():
    """Ежедневный бэкап БД в BACKUP_HOUR + свежий снимок при старте бота."""
    first_run = True
    while True:
        try:
            await asyncio.sleep(600)
            BACKUP_DIR.mkdir(parents=True, exist_ok=True)
            now = time.localtime()
            today = time.strftime("%Y%m%d", now)
            has_today = any(p.name.startswith("game_" + today)
                            for p in BACKUP_DIR.glob("game_*.db"))
            if _backup_due(now, has_today, first_run):
                await db.backup_to(str(BACKUP_DIR / ("game_" + time.strftime("%Y%m%d_%H%M") + ".db")))
                log.info("backup_sweeper: создан бэкап %s", time.strftime("%Y%m%d_%H%M"))
                _prune_backups(BACKUP_DIR)
                # Заодно уборка: старые ручные копии, снимки кода и разовые
                # выгрузки прогонов — по правилам game/janitor.py.
                from game import janitor
                doomed, freed = janitor.cleanup(apply=True)
                if doomed:
                    log.info("janitor: убрано %s объектов, %s", len(doomed), freed)
                # Старая десятина в журналах казны братчин: пишется десятками
                # в час, а нужна только суточной сводке (срок — в janitor).
                tithe_gone = await db.prune_treasury_tithe(janitor.tithe_cutoff())
                if tithe_gone:
                    log.info("janitor: старой десятины в журналах казны убрано %s записей",
                             tithe_gone)
                # Старые записи журнала движений ресурсов: по ним разбирают
                # пропажи, но месячной глубины для этого довольно.
                log_gone = await db.prune_res_log(janitor.res_log_cutoff())
                if log_gone:
                    log.info("janitor: старых записей журнала ресурсов убрано %s",
                             log_gone)
            first_run = False
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.exception("backup_sweeper: %s", exc)


async def market_sweeper():
    """Лоты рынка живут максимум 48 часов, потом снимаются (остаток возвращается)."""
    while True:
        try:
            await asyncio.sleep(3600)
            expired = await db.expire_market_orders()
            if expired:
                log.info("market_sweeper: %s лотов истекло и снято", expired)
            now = int(time.time())
            await db.cleanup_old_pending(now)
            # Молчание закрывшим сообщения — со сроком: истёкшее убираем здесь.
            await db.purge_expired_notify_mutes(now)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.exception("market_sweeper: %s", exc)


async def _fire_event(vk_id, now):
    """Одно случайное событие игроку: ресурсы/серебро/наука или караван."""
    player = await db.get_player(vk_id)
    if not player:
        await db.reschedule_event(vk_id, now + random.randint(config.EVENT_MIN_GAP_SEC, config.EVENT_MAX_GAP_SEC))
        return
    levels = await db.get_levels(vk_id)
    kleti = levels.get("kleti", {}).get("level", 0)
    # Масштаб экономики: уровень Городища (1–5) — находки и караваны растут с игроком.
    scale = max(1, min(5, levels.get("gorodishe", {}).get("level", 1) or 1))
    from game.events import pick_event, apply_event
    ev = pick_event()
    if ev.code == "caravan":
        guards = random.randint(150, 450) * scale
        loot = {"gold": random.randint(400, 900) * scale,
                random.choice(["wood", "grain", "stone", "iron"]): random.randint(120, 300) * scale}
        await db.spawn_caravan(vk_id, now + config.CARAVAN_WINDOW_SEC, loot, guards)
        kb = Keyboard(inline=True)
        kb.row().add(Text("🛡 Разграбить караван"))
        await notify(vk_id,
                     "🐎 Мимо твоих земель идёт купеческий караван с добром. "
                     "Охрана — примерно {} воинов. Набег: «караван разграбить».".format(guards),
                     keyboard=kb.get_json())
    else:
        text, changes, silver, sp = apply_event(ev.code, player, kleti, scale)
        if text:
            # В журнал — первая строка вести о событии: по ней видно, откуда
            # пришло и куда ушло, без поисков в «Вестях».
            note = text.splitlines()[0].strip()[:80]
            overflow = {}
            if changes:
                neg = {r: -v for r, v in changes.items() if v < 0}
                pos = {r: v for r, v in changes.items() if v > 0}
                if neg:
                    await db.deduct_resources(vk_id, {r: v for r, v in neg.items()},
                                              kind="event", note=note)
                if pos:
                    overflow = await db.apply_loot(vk_id, pos, kind="event", note=note)
            if silver:
                await db.apply_loot(vk_id, {"silver": silver}, kind="event", note=note)
            if sp:
                await db.add_science_points(vk_id, sp)
            # Находка не влезла в амбары — весть говорит об этом сразу: иначе
            # игрок ищет пропажу в журнале.
            over = overflow_line(overflow)
            await notify(vk_id, "{}\n{}".format(text, over) if over else text)
    await db.reschedule_event(vk_id, now + random.randint(config.EVENT_MIN_GAP_SEC, config.EVENT_MAX_GAP_SEC))


async def event_sweeper():
    """Случайные события каждые ~1.5–2 часа на игрока + караваны."""
    while True:
        try:
            await asyncio.sleep(config.EVENT_CHECK_SEC)
            now = int(time.time())
            # Игроки без расписания (созданные до введения событий) — выдаём первое событие.
            for vk_id in await db.get_eventless_players():
                await db.reschedule_event(vk_id, now + random.randint(config.EVENT_MIN_GAP_SEC, config.EVENT_MAX_GAP_SEC))
            for vk_id in await db.get_event_candidates(now):
                try:
                    await _fire_event(vk_id, now)
                except Exception:
                    log.exception("event_sweeper: игрок %s", vk_id)
            expired = await db.cleanup_expired_caravans(now)
            if expired:
                log.info("event_sweeper: %s караванов ушли неразграбленными", expired)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.exception("event_sweeper: %s", exc)

async def compute_server_arch_power() -> int:
    """Мощь орды Архикургана: 40% суммарной боевой мощи сервера.

    Учитываем все войска игроков: в городах, в походах (marches) и в
    гарнизонах владений. Наука/артефакты не считаем — только живую силу,
    чтобы орда росла вместе с ростом армий.
    """
    from game.archkurgan import compute_arch_power
    from game.estates import attack_power

    total = 0.0
    try:
        armies = await db.get_all_armies()
    except Exception as exc:
        log.exception("compute_server_arch_power: %s", exc)
        return 5000
    for army in armies.values():
        try:
            total += attack_power(army or {})
        except Exception:
            continue
    try:
        marches = await db.get_all_marches()
        for m in marches:
            total += attack_power(m.get("army") or {})
    except Exception:
        pass
    try:
        garr = await db.get_all_garrisons()
        for g in garr:
            total += attack_power(g.get("army") or {})
    except Exception:
        pass
    return compute_arch_power(int(total))


async def _arch_kurgan_tick():
    """Ежечасовой тик Архикургана: спавн, эскалация, grace week, атаки 2×/день."""
    import time as _time
    from game.archkurgan import (
        ArchkurganState, generate_army_from_proportions,
        horde_size_for_power, tick_archkurgan,
    )
    from game.balance import ARCHKURGAN_GRACE_DAYS
    now = _time.time()
    raw = await db.get_arch_kurgan_state()
    state = ArchkurganState(**raw) if raw else ArchkurganState()
    was_alive = state.alive

    # Первый тик после запуска бота: Архикурган пробуждается на 10-й день
    # с неделей покоя (все волны атак начинаются только после grace_end).
    # Мощь орды = 40% суммарной атаки сервера (compute_arch_power), а размер
    # армии масштабируется от мощи, чтобы штурм был по-настоящему тяжёлым.
    if state.spawn_time is None:
        state.spawn_time = now
        state.grace_end = now + ARCHKURGAN_GRACE_DAYS * 86400
        state.arch_power = await compute_server_arch_power()
        state.remaining_army = generate_army_from_proportions(
            horde_size_for_power(state.arch_power))
        state.last_escalation_update = now
        state.hit_cities_this_wave = set()
        state.pool = {}

    state = tick_archkurgan(state, now, server_arch_power=await compute_server_arch_power())

    # Орда встала после падения — об этом знает весь мир: орда уходит в степь
    # молча, и без вести игроки узнают о её возвращении только по первой волне.
    if state.alive and not was_alive:
        await _arch_kurgan_notify_revival(state)

    if state.alive and state.spawn_time and now >= (state.grace_end or 0):
        import datetime
        utc_now = datetime.datetime.utcfromtimestamp(now)
        hour = utc_now.hour
        minute = utc_now.minute

        # Окно шире периода задачника (5 мин) — иначе проход может ни разу в него
        # не попасть: предупреждение за полчаса шло только в одну минуту из пяти
        # и доставалось игрокам через раз. От повторов стережёт ключ волны.
        attack_hours = {9, 17}
        notify_hours = {8, 16}
        attack_window = 10
        notify_window = range(30, 40)
        # Ключи старше сегодняшнего дня не нужны: день прошёл — волна своё отыграла.
        state.hit_cities_this_wave = {k for k in state.hit_cities_this_wave
                                      if str(utc_now.date()) in k}

        if hour in attack_hours and minute < attack_window:
            wave_key = "{}-{}".format(utc_now.date(), hour)
            if wave_key not in state.hit_cities_this_wave:
                state.hit_cities_this_wave.add(wave_key)
                await _arch_kurgan_attack_wave(state)

        if hour in notify_hours and minute in notify_window:
            notify_key = "notify-{}-{}".format(utc_now.date(), hour)
            if notify_key not in state.hit_cities_this_wave:
                state.hit_cities_this_wave.add(notify_key)
                await _arch_kurgan_notify_wave(state)

    from dataclasses import asdict
    await db.set_arch_kurgan_state(asdict(state))


async def _arch_kurgan_attack_wave(state):
    """Волна атак Архикургана на ~30% городов.

    Орда не просто жжёт чужое добро: часть запасов она свозит в своё
    становище — в сокровищницу, которая копится, пока орда жива, и достаётся
    тем, кто её сокрушит (state.pool). Серебро не трогается: оно не грабится.
    """
    from game.archkurgan import compute_city_attack_power, siphon_to_pool
    import random

    players = await db.get_all_players()
    targets = [p for p in players if p.get("map_x") is not None and p.get("map_y") is not None]
    if not targets:
        return

    num_targets = max(1, int(len(targets) * 0.3))
    hit_players = random.sample(targets, min(num_targets, len(targets)))

    city_power = compute_city_attack_power(state.arch_power, state.escalation)
    state.pool = state.pool or {}

    log.info("Archkurgan wave: %d cities hit, power=%d", len(hit_players), city_power)

    for p in hit_players:
        vk_id = p["vk_id"]
        levels = await db.get_levels(vk_id)
        from game.raids import defense_power
        army = await db.get_army(vk_id)
        def_power = defense_power(army, levels.get("chastokol", {}).get("level", 0))

        damage_mult = max(0.2, 1.0 - def_power / max(1, city_power))
        taken = siphon_to_pool(state.pool, p, damage_mult)
        for res, amount in taken.items():
            await db.execute_update(
                "UPDATE players SET {} = MAX(0, {} - ?) WHERE vk_id = ?".format(res, res),
                (amount, vk_id))

        from game.messaging import notify
        msg = "💀 Архикурган обрушил волну на твой город!"
        if taken:
            msg += "\nОрда увезла в своё становище: {}".format(", ".join(
                "{} −{}".format(RES_TITLES.get(r, r), v) for r, v in taken.items()))
        else:
            msg += "\nПоживиться орде было нечем — дворы пусты."
        msg += "\nСила орды: {} · Твоя оборона: {}".format(city_power, round(def_power))
        msg += "\nПобить орду — и её сокровищница твоя."
        await notify(vk_id, msg)


async def _arch_kurgan_notify_wave(state):
    """Уведомление за 30 мин до волны атак."""
    from game.messaging import notify

    players = await db.get_all_players()
    for p in players:
        if p.get("map_x") is not None:
            await notify(p["vk_id"], "💀 Через 30 минут Архикурган обрушит волну атак! Укрепляй оборону.")


async def _arch_kurgan_notify_revival(state):
    """Вести о пробуждении орды: игроку важен день, когда пойдут волны."""
    import datetime
    from game.messaging import notify

    msg = "💀 Архикурган пробудился! Орда вернулась в степь."
    if state.grace_end:
        when = datetime.datetime.fromtimestamp(state.grace_end)
        msg += "\n🛡 Неделя покоя до {:%d.%m} — потом волны на города.".format(when)
    players = await db.get_all_players()
    for p in players:
        if p.get("map_x") is not None:
            await notify(p["vk_id"], msg)


async def arch_kurgan_sweeper():
    """Фоновая задача Архикургана: тик каждые 5 минут (атаки 2×/день)."""
    while True:
        try:
            await asyncio.sleep(300)
            await _arch_kurgan_tick()
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.exception("arch_kurgan_sweeper: %s", exc)