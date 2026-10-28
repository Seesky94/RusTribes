# -*- coding: utf-8 -*-
"""Караван другому игроку: груз несут обозники, охрана идёт при них.

Караван идёт как поход, а не как мгновенная посылка: отряд (обозники и
охрана) уходит из города по-настоящему, путь считается по его составу —
конница тянет вперёд, обоз придерживает. В дороге караван видит чужой дозор,
и конница может его перехватить: тогда бой ведёт охрана, а не возчики.

Возчиков под груз подбирает сам движок, если игрок их не назвал: короткая
«дань X Y дерево 100», кнопка с чужой карточки и полный «караван …» —
один и тот же путь и одно правило.

По прибытии груз сдаётся: городу — в амбары, крепости — в казну братчины.
То, что не влезло, возвращается с обозом отправителю (см. `_deliver_caravan`),
а сам отряд идёт домой обратным маршем.

Серебро караваном не возят: оно не добро, а счёт за заслуги перед братчиной.
"""

import time

import config
import db
from game import worldmap
from game.keep_war import KEEP_GIFT
from game.textfmt import plural

# Караван игроку: груз идёт в амбары города на клетке.
CARAVAN_KIND = "caravan"
# Ресурсы, которые вообще возят: серебра тут нет намеренно.
CARGO_RES = ("gold", "wood", "grain", "stone", "iron")


def cargo_total(cargo: dict) -> int:
    """Сколько всего единиц груза в караване."""
    return int(sum(v for v in (cargo or {}).values() if v > 0))


def clean_cargo(cargo: dict) -> dict:
    return {r: int(v) for r, v in (cargo or {}).items() if int(v) > 0}


def clean_army(army: dict) -> dict:
    return {s: int(c) for s, c in (army or {}).items() if int(c) > 0}


def carriers_capacity(carriers: dict, learned=None) -> int:
    """Сколько унесут обозники — вся вместимость каравана их ношей.

    Науки считает тот же счёт, что и у рати: «Обозное дело» поднимает ношу
    каждому носителю, а не только в походе.
    """
    from game.battle import carry_capacity
    return carry_capacity(clean_army(carriers), learned=learned)


def carriers_needed(cargo: dict, learned=None) -> int:
    """Сколько обозников поднимут груз — по ноше одного возчика."""
    total = cargo_total(cargo)
    if total <= 0:
        return 0
    one = max(1, carriers_capacity({"carrier": 1}, learned))
    return -(-total // one)


def split_pairs(parts) -> tuple:
    """«дерево 500 обозники 5 пехота 20» → ({груза}, {войска}).

    Слова идут парами и в любом порядке: слово называет либо ресурс, либо род
    (`game.market.RESOURCE_NAMES`, `game.units.resolve_unit`).
    """
    from game.market import RESOURCE_NAMES
    from game.units import resolve_unit
    aliases = {name: code for code, name in RESOURCE_NAMES.items()}
    cargo, army = {}, {}
    for i in range(0, len(parts) - 1, 2):
        word, count = parts[i], parts[i + 1]
        if not str(count).isdigit():
            continue
        n = int(count)
        code = aliases.get(word, word)
        if code in CARGO_RES:
            cargo[code] = cargo.get(code, 0) + n
            continue
        unit = resolve_unit(word)
        if unit:
            army[unit.code] = army.get(unit.code, 0) + n
    return cargo, army


async def plan(player, x, y, cargo, army) -> tuple:
    """Проверяет караван: (что мешает, вид, цель, войско в дорогу).

    Вид — `CARAVAN_KIND` для города или `KEEP_GIFT` для крепости; он один на
    всю дорогу: по нему задачник знает, куда сдавать груз. Обоз решается здесь
    же: назвал игрок возчиков — идут названные, не назвал — берём из города
    столько, сколько поднимет груз. Поэтому войско смотрят только тогда, когда
    беды нет: при беде в дорогу не пойдёт ничего.
    """
    cargo, army = clean_cargo(cargo), clean_army(army)
    if not cargo:
        return "Караван без груза не ходит.", None, None, army
    if any(r not in CARGO_RES for r in cargo):
        return ("Караваном возят золото, дерево, еду, камень и железо.",
                None, None, army)
    city = await db.get_city_at(int(x), int(y))
    keep = None if city else await db.get_keep_at(int(x), int(y))
    if not city and not keep:
        return "Там ни города, ни крепости.", None, None, army
    if city and int(city["vk_id"]) == int(player["vk_id"]):
        return "Самому себе караван не шлют.", None, None, army
    if keep:
        clan = await db.get_member_clan(player["vk_id"])
        if clan and int(clan["id"]) == int(keep["clan_id"]):
            return ("📦 В свою казну вносят из братчины — «братчина взнос».",
                    None, None, army)
    learned = await db.get_sciences(player["vk_id"])
    stock = await db.get_army(player["vk_id"])
    if not army.get("carrier"):
        need = carriers_needed(cargo, learned)
        carriers = int(stock.get("carrier", 0) or 0)
        if carriers < need:
            if not carriers:
                return "Груз несут обозники, а в городе их нет.", None, None, army
            return ("Груз {} унесут {} {} — в городе {}."
                    .format(cargo_total(cargo), need,
                            plural(need, "обозник", "обозника", "обозников"),
                            carriers)), None, None, army
        army["carrier"] = need
    capacity = carriers_capacity({"carrier": army["carrier"]}, learned)
    if cargo_total(cargo) > capacity:
        return ("Не хватит обоза: {} {} унесут {}, а груза {}."
                .format(army["carrier"],
                        plural(army["carrier"], "обозник", "обозника", "обозников"),
                        capacity, cargo_total(cargo))), None, None, army
    if await db.count_recent_transfers(player["vk_id"]) >= config.TRANSFER_MAX_PER_DAY:
        return ("Много караванов за сутки (максимум {})."
                .format(config.TRANSFER_MAX_PER_DAY)), None, None, army
    have = stock
    short = {s: n for s, n in army.items() if n > int(have.get(s, 0) or 0)}
    if short:
        from game.units import UNIT_BY_CODE
        return ("В городе нет столько войска: {}.".format(", ".join(
            "{} ×{}".format(UNIT_BY_CODE[s].title if s in UNIT_BY_CODE else s, n)
            for s, n in short.items()))), None, None, army
    from screens.common import RES_TITLES
    missing = {r: v for r, v in cargo.items() if v > int(player.get(r, 0) or 0)}
    if missing:
        # Двоеточие — потому что имена ресурсов тут в именительном падеже.
        return "Не хватает: {}.".format(", ".join(
            RES_TITLES.get(r, r).lower() for r in missing)), None, None, army
    return None, (KEEP_GIFT if keep else CARAVAN_KIND), (city or keep), army


async def eta(player, x, y, army) -> int:
    """Сколько секунд идёт караван: путь считается по составу отряда."""
    from game import march
    px = player["map_x"] if player["map_x"] is not None else 100
    py = player["map_y"] if player["map_y"] is not None else 100
    return worldmap.travel_seconds(
        px, py, int(x), int(y),
        config.MARCH_BASE_REINFORCE, config.MARCH_PER_DIST_REINFORCE,
        speed_mult=await march.speed_mult(player["vk_id"]), army=clean_army(army))


async def send(player, x, y, cargo, army) -> tuple:
    """Снаряжает караван. Возвращает (получилось, ответ игроку).

    Заявки идут в том же порядке, что у похода: сперва отряд уходит из города
    (`db.take_army` — два нажатия подряд не выведут одних и тех же дважды),
    потом списывается груз. Любой отказ возвращает и то, и другое.
    """
    from game.messaging import res_text
    from screens.common import army_lines, fmt_duration
    cargo = clean_cargo(cargo)
    problem, kind, target, army = await plan(player, x, y, cargo, army)
    if problem:
        return False, problem
    if not await db.take_army(player["vk_id"], army):
        return False, "Войско уже ушло."

    async def give_back():
        for slot, cnt in army.items():
            await db.add_army(player["vk_id"], slot, cnt)

    where = target["city_name"] if kind == CARAVAN_KIND else "крепость «{}»".format(
        target["name"])
    if not await db.spend_resources(
            player["vk_id"], cargo, kind="caravan",
            note="караван в {}".format(where)):
        await give_back()
        return False, "Не хватает добра — караван не вышел."
    dur = await eta(player, x, y, army)
    try:
        await db.schedule_transfer(player["vk_id"], int(x), int(y), cargo,
                                   int(time.time()) + dur, kind=kind, army=army)
    except Exception:
        await db.apply_loot(player["vk_id"], cargo, kind="caravan",
                            note="караван не вышел")
        await give_back()
        return False, "Не удалось отправить караван: добро и обоз вернулись."

    from game.messaging import notify, notify_clan_members
    who = player["city_name"] or "соседа"
    heading = "в «{}»".format(target["city_name"]) if kind == CARAVAN_KIND \
        else "к крепости «{}»".format(target["name"])
    on_road = "{} — будет через {}".format(res_text(cargo), fmt_duration(dur))
    if kind == CARAVAN_KIND:
        await notify(target["vk_id"], "🐎 К тебе идёт караван от «{}»: {}."
                     .format(who, on_road))
    else:
        await notify_clan_members(int(target["clan_id"]),
                                  "🐎 К крепости «{}» идёт караван от «{}»: {}."
                                  .format(target["name"], who, on_road))
    body = "📦 Караван {} ({},{}): {}.".format(heading, int(x), int(y),
                                               res_text(cargo))
    guard = ", ".join(army_lines(army))
    tail = "В пути {}.".format(fmt_duration(dur))
    return True, "\n".join(part for part in (body, guard, tail) if part)
