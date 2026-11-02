"""Экран замка братчины: Застава … Кремль, Скрижаль и общие дела.

Застава ставится сразу главой (имя и клетка). Дальше у братчины два счёта:
участники кладут очки науки в **Скрижаль**, глава и старшины за них
**исследуют** дело — и только после этого его можно **поставить**, заплатив
ресурсами казны. Ступени крепости и общие дела (здания) устроены одинаково,
разница в том, что здание растёт уровнями: каждая ступенька — своя стройка,
свой срок и свой перк.

Экранов четыре, и они не повторяют друг друга:

* главный — что это за крепость и что в ней есть;
* «📜 Скрижаль» — вклад очков и **исследования** (что братчина может открыть);
* «🏯 Стройка» — только то, что можно поставить **сейчас**, шаг за шагом;
* «🛡 Гарнизон» — кто в крепости сейчас и что туда отправляют.

Чужая крепость — это `screens/keep_foreign`, общий поход дружины от крепости —
`screens/rally` и `game.campaign`. Числа и правила — в `game.keep`.
"""

import re
import time

from vkbottle import Keyboard, Text

import db
from game.keep import (KEEP_TECHS, TECH_BY_CODE, build_cost_text, build_lack,
                       build_problem, cells_busy, done_text, keep_facts, level_cost,
                       level_effect, level_gives, level_of, level_sec, level_short,
                       level_title, max_level_of, next_level, place_problem,
                       research_done_text, science_bonus, tech_level,
                       tech_problem, treasury_glance, valid_name)
from game.clan_rights import can_found_keep, deny_text, may
from game.market import RESOURCE_NAMES
from game.textfmt import amount_word, warriors
from game.messaging import notify_clan_members
from game import worldmap
from screens.common import fmt_wait

# Метка крепости — один знак на всю игру: его рисует карта (game.worldmap),
# отсюда он же идёт на кнопки и в карточки. Уровень в подписи меняется,
# поэтому роутер ведёт такие команды по префиксу, а не по списку алиасов.
KEEP_MARK = worldmap.KEEP_MARK

# Поход из крепости: дружина сходится в ней, а удар идёт оттуда (game.campaign).
CAMPAIGN_BUTTON = "⚔ Поход из крепости"

# Гарнизон крепости: им она и держится в бою (game/keep_war). Гарнизоны живут по
# клетке, поэтому у крепости тот же отбор, что у города и владения: подмога
# приходит маршем `reinforce` и встаёт в `garrisons` (`game/resolve`).
GARRISON_BUTTON = "🛡 Гарнизон"
GARRISON_SEND_BUTTON = "🛡 Отправить гарнизон"


def can_build(clan) -> bool:
    """Умы и добро братчины — дело казначея (см. game/clan_rights.py).

    Исследование (очки) и стройка (ресурсы казны) — один и тот же счёт
    братчины, поэтому и одно право. Пока чина нет, дело ведут глава и
    старшины.
    """
    return may(clan, "treasury")


def keep_button(level) -> str:
    """Кнопка крепости в братчине: имя ступени, а не «крепость ур. 3».

    Зовётся только из меню братчины: на карте крепость стоит под своим именем
    (см. screens/map.kb_map_keyboard) — ступень там ничего не добавляет.
    """
    info = level_of(level)
    if info.level == 1:
        return "{} На Заставу".format(KEEP_MARK)
    return "{} В {}".format(KEEP_MARK, info.name)


def found_button() -> str:
    return "{} Основать Заставу".format(KEEP_MARK)


def kb_keep():
    """Кнопки главного экрана крепости: Скрижаль, стройка, гарнизон и поход.

    «🏯 Стройка», а не «🏗 Строительство»: та кнопка в игре занята городскими
    постройками, и две почти одинаковые подписи только путали бы игрока.
    """
    kb = Keyboard(inline=True)
    kb.row().add(Text("📜 Скрижаль")).add(Text("{} Стройка".format(KEEP_MARK)))
    kb.row().add(Text(GARRISON_BUTTON)).add(Text(GARRISON_SEND_BUTTON))
    kb.row().add(Text(CAMPAIGN_BUTTON))
    kb.row().add(Text("🏠 Главная")).add(Text("Назад"))
    return kb


def research_state(tech, keep, techs) -> str:
    """Метка исследования: изучено, идёт или закрыто с причиной."""
    techs = set(techs or ())
    if tech.code in techs:
        return "✅"
    if keep["tech_code"] == tech.code:
        return "📜"
    if tech_problem(tech, keep, techs):
        return "🔒"
    return "📜"


def build_state(tech, keep, techs, built, clan=None) -> str:
    """Метка постройки: стоит, идёт, не по казне или ещё не изучена.

    Казну спрашиваем, когда её дали (`clan`): тогда метка честная — «🏯» значит
    «можно ставить сейчас», а «🔒» — «пока нечем». Цена рядом всё равно стоит:
    видно, чего собирать.
    """
    techs, built = set(techs or ()), built or {}
    if tech.raises:
        if int(keep["level"] or 1) >= tech.raises:
            return "✅"
    elif tech_level(tech, built) >= max_level_of(tech):
        return "✅"
    if keep["build_code"] == tech.code:
        return KEEP_MARK
    if build_problem(tech, keep, techs, clan, built):
        return "🔒"
    return KEEP_MARK


async def settle(clan_id: int) -> None:
    """Доводит созревшее прямо на экране, не дожидаясь фонового свипа.

    Завершение забирает заявка, поэтому свип и экран не выдадут его дважды.
    """
    now = int(time.time())
    for _cid, code in await db.finish_keep_researches_due(now, clan_id):
        text = research_done_text(code)
        if text:
            await notify_clan_members(clan_id, text)
    for _cid, code, level in await db.finish_keep_builds_due(now, clan_id):
        text = done_text(code, level)
        if text:
            await notify_clan_members(clan_id, text)


def open_research(keep, techs) -> list:
    """Что братчина может открыть сейчас: ближайшая ступень и доступные здания.

    Всё, что закрыто ступенью или занятой ячейкой, в Скрижали не висит: игроку
    нужен следующий шаг, а не дерево на десять экранов. Ячейку занимаем по
    порядку списка — так же посчитает и само исследование
    (`game.keep.tech_problem`), поэтому список и кнопки не спорят.
    """
    techs = set(techs or ())
    level = int(keep["level"] or 1)
    free_cells = level_of(level).cells - cells_busy(techs)
    open_techs = []
    for tech in KEEP_TECHS:
        if tech.code in techs:
            continue
        if tech.raises:
            if tech.raises == level + 1:
                open_techs.append(tech)
            continue
        if level < tech.need_level or (tech.cell and free_cells <= 0):
            continue
        if tech.cell:
            free_cells -= 1
        open_techs.append(tech)
    return open_techs


async def clan_science_rate(clan_id: int, built) -> float:
    """Сколько очков науки братчина собирает в час — тем же счётом, что тик.

    У каждого участника свой двор, капище, науки и знамёна, поэтому их прибавки
    складываются (`game.tick.science_per_hour` и знамёна), а «Книжная палата»
    умножает итог: она учит всю братчину (см. `game/tick.py`).
    """
    from game.banners import banner_effects
    from game.tick import science_per_hour

    total = 0.0
    for member in await db.clan_science_inputs(int(clan_id)):
        total += (science_per_hour(member["levels"], member["learned"])
                  * banner_effects(member["banners"])["science"])
    return total * (1 + science_bonus(built))


def _research_lines(keep, techs) -> list:
    """Скрижаль: что осталось открыть — по строке на дело и недостача в очках."""
    open_techs = open_research(keep, techs)
    have = float(keep["science_points"] or 0)
    lines = []
    steps = [t for t in open_techs if t.raises]
    if steps:
        lines.append("Ступени крепости:")
        for tech in steps:
            lines.append("  {} {} — {} очков · исследование {}".format(
                research_state(tech, keep, techs), level_short(tech.raises),
                tech.sp, fmt_wait(tech.sec)))
            lines.extend(_lack_lines(tech.sp, have))
    buildings = [t for t in open_techs if not t.raises]
    if buildings:
        lines.append("Здания:")
        for tech in buildings:
            lines.append("  {} {} — {} · {} очков · исследование {} · {} ур.".format(
                research_state(tech, keep, techs), tech.title, tech.effect,
                tech.sp, fmt_wait(tech.sec), max_level_of(tech)))
            lines.extend(_lack_lines(tech.sp, have))
    if not lines:
        lines.append("Открыто всё.")
    return lines


def _lack_lines(price: float, have: float) -> list:
    """Сколько очков не хватает до дела. Срок копилки не гадаем."""
    missing = int(round(float(price) - float(have)))
    if missing <= 0:
        return []
    return ["     Не хватает {}".format(missing)]


def _work_rows(keep, techs, built) -> list:
    """Что можно поставить прямо сейчас: ближайшая ступень и открытые здания.

    Остальное здесь намеренно не показываем: игроку нужен следующий шаг, а не
    список на десять экранов. Что ещё не изучено — видно в Скрижали.
    """
    rows = []
    for tech in KEEP_TECHS:
        if tech.code not in set(techs or ()):
            continue
        if tech.raises:
            if int(keep["level"] or 1) >= tech.raises:
                continue
        elif tech_level(tech, built) >= max_level_of(tech):
            continue
        level = next_level(tech, built)
        rows.append((tech, level))
    return rows


async def send_keep(message, player, clan, keep):
    """Главный экран крепости: что это за ступень и что в крепости есть."""
    await settle(clan["id"])
    keep = await db.get_keep(clan["id"])
    if not keep:
        await send_no_keep(message, player, clan)
        return
    techs = await db.get_keep_techs(clan["id"])
    built = await db.get_keep_built(clan["id"])
    info = level_of(keep["level"])
    facts = keep_facts(keep, built)
    lines = [
        "{} «{}» — братчина «{}»".format(KEEP_MARK, keep["name"], clan["name"]),
        "📍 ({}, {})".format(keep["x"], keep["y"]),
        "{} {}".format(KEEP_MARK, level_short(keep["level"])),
    ]
    for row in level_gives(keep["level"]):
        lines.append("   {}".format(row))
    if facts["wall"]:
        lines.append("   Стена: {} ур. · прочность {}".format(
            facts["wall"], facts["hp"]))
    else:
        lines.append("   Стены нет")
    lines.append("📜 В Скрижали: {} из {} очков".format(
        int(keep["science_points"] or 0), info.vault))
    done = [(t, tech_level(t, built)) for t in KEEP_TECHS
            if not t.raises and tech_level(t, built)]
    lines.append("🏗 Здания:")
    if done:
        for tech, level in done:
            lines.append("   {} {} ур. — {}".format(tech.title, level,
                                                    level_effect(tech, level)))
    else:
        lines.append("   —")
    if keep["tech_code"]:
        tech = TECH_BY_CODE.get(keep["tech_code"])
        left = max(0, int(keep["tech_ready_at"]) - int(time.time()))
        if tech:
            lines.append("📜 Идёт исследование: «{}» — осталось {}".format(
                tech.title, fmt_wait(left)))
    if keep["build_code"]:
        tech = TECH_BY_CODE.get(keep["build_code"])
        left = max(0, int(keep["build_ready_at"]) - int(time.time()))
        if tech:
            lines.append("{} Идёт стройка: «{}» — осталось {}".format(
                KEEP_MARK,
                level_title(tech, int(keep["build_level"] or next_level(tech, built))),
                fmt_wait(left)))
    lines.extend(await _keep_help_lines(player, keep))
    await message.answer("\n".join(lines), keyboard=kb_keep().get_json())
    await db.set_menu(player["vk_id"], "keep")


async def _keep_help_lines(player, keep) -> list:
    """Что стоит и что идёт в крепость подмогой и какая рать идёт её бить.

    Подмога в крепости — те же гарнизоны, что защищают город, поэтому строки
    берём у того же помощника. Идущую рать братчина видит заранее: крепость
    теперь воюет, и знать о походе нужно до него, а не после (game/keep_war).
    """
    from screens.attacks import _city_help_block
    lines, _own = await _city_help_block(player, keep["x"], keep["y"])
    now = int(time.time())
    # Общий поход: дружина сходится в самой крепости и ждёт срока (game.campaign).
    campaign = await db.get_campaign(int(keep["clan_id"]))
    if campaign:
        total = sum(sum(c["army"].values()) for c in campaign["contributions"])
        left = max(0, int(campaign["arrive_at"]) - now)
        lines.append("⚔ Дружина сходится здесь: {}"
                     "\n   цель ({},{}) · выступит {}".format(
                         warriors(total), campaign["x"], campaign["y"],
                         fmt_wait(left) if left else "вот-вот"))
    for march in await db.get_active_marches(now):
        if march.get("kind") != "attack" or march.get("target_kind") != "keep":
            continue
        if int(march.get("target_id") or 0) != int(keep["clan_id"]):
            continue
        who = await db.get_player(march["vk_id"])
        left = max(0, int(march.get("ready_at") or 0) - now)
        lines.append("⚔ Идёт рать от «{}» — прибудет через {}".format(
            (dict(who).get("name") if who else "Неизвестный"), fmt_wait(left)))
    return lines


async def send_keep_garrison(message, player, clan, keep):
    """Кто в крепости: стоящие рати и идущая подмога, от кого и сколько.

    Гарнизон у крепости тот же, что у города: рати стоят по клетке
    (`garrisons`), поэтому строки собирает общий помощник — им же живёт и
    главный экран крепости. Свою рать отсюда же можно вернуть домой.
    """
    from screens.attacks import _city_help_block

    x, y = int(keep["x"]), int(keep["y"])
    lines = ["🛡 Гарнизон крепости «{}» ({}, {})".format(keep["name"], x, y)]
    help_lines, own = await _city_help_block(player, x, y)
    if help_lines:
        lines.extend(help_lines)
    else:
        lines.append("🔸 Гарнизона в крепости нет.")
    kb = Keyboard(inline=True)
    kb.row().add(Text(GARRISON_SEND_BUTTON))
    if own:
        # Свою рать из крепости возвращают тем же путём, что из владения.
        kb.row().add(Text("🏠 Вернуть гарнизон {} {}".format(x, y)))
    kb.row().add(Text("🏠 Главная")).add(Text("Назад"))
    await message.answer("\n".join(lines), keyboard=kb.get_json())
    await db.set_menu(player["vk_id"], "keep:garrison")


async def send_no_keep(message, player, clan):
    """Крепости ещё нет: главе — кнопка основания, остальным — факт."""
    founder = can_found_keep(clan)
    kb = Keyboard(inline=True)
    if founder:
        kb.row().add(Text(found_button()))
    kb.row().add(Text("🏠 Главная")).add(Text("Назад"))
    if founder:
        txt = "{} У братчины «{}» крепости ещё нет.".format(KEEP_MARK, clan["name"])
    else:
        txt = "{} Братчина «{}» ещё не поставила крепость.".format(
            KEEP_MARK, clan["name"])
    await message.answer(txt, keyboard=kb.get_json())
    await db.set_menu(player["vk_id"], "keep")


async def send_keep_vault(message, player, clan, keep):
    """Скрижаль: вклад очков, переписка казны и исследования — что откроется."""
    await settle(clan["id"])
    keep = await db.get_keep(clan["id"])
    techs = await db.get_keep_techs(clan["id"])
    built = await db.get_keep_built(clan["id"])
    cap = level_of(keep["level"]).vault
    science_rate = await clan_science_rate(int(clan["id"]), built)
    lines = [
        "📜 Скрижаль братчины «{}»".format(clan["name"]),
        "   Вклад: {} из {} очков".format(int(keep["science_points"] or 0), cap),
        "   У тебя: {:.0f} очков науки".format(player["science_points"] or 0),
    ]
    if science_rate > 0:
        lines.append("   Братчина собирает {} очков в час".format(
            round(science_rate, 1)))
    contrib = await db.get_keep_contrib(clan["id"])
    if contrib:
        lines.append("Кто сколько положил:")
        for row in contrib[:6]:
            lines.append("   • {} — {:.0f}".format(row["name"] or "Игрок", row["amount"]))
    if keep["tech_code"]:
        tech = TECH_BY_CODE.get(keep["tech_code"])
        left = max(0, int(keep["tech_ready_at"]) - int(time.time()))
        if tech:
            lines.append("📜 Идёт исследование: «{}» — осталось {}".format(
                tech.title, fmt_wait(left)))
    lines.extend(_research_lines(keep, techs))
    kb = Keyboard(inline=True)
    kb.row().add(Text("📜 Внести 1000")).add(Text("📜 Внести 5000"))
    kb.row().add(Text("📜 Внести всё"))
    if can_build(clan) and not keep["tech_code"]:
        available = [t for t in KEEP_TECHS
                     if t.code not in techs and not tech_problem(t, keep, techs)]
        for i in range(0, len(available), 2):
            row = kb.row()
            for tech in available[i:i + 2]:
                row.add(Text("📜 изучить {}".format(tech.title)))
    kb.row().add(Text("🏠 Главная")).add(Text("Назад"))
    await message.answer("\n".join(lines), keyboard=kb.get_json())
    await db.set_menu(player["vk_id"], "keep:vault")


async def send_keep_build(message, player, clan, keep):
    """Стройка: что братчина ставит сейчас, чего это просит и чего не хватает."""
    await settle(clan["id"])
    keep = await db.get_keep(clan["id"])
    techs = await db.get_keep_techs(clan["id"])
    built = await db.get_keep_built(clan["id"])
    # В казне показываем только те припасы, которых стройки и просят: иначе
    # игрок читает про еду, которая ни одному делу не нужна.
    needs = sorted({r for t in KEEP_TECHS for r in _tech_costs(t)})
    rows = _work_rows(keep, techs, built)
    lines = [
        "{} Стройка — братчина «{}»".format(KEEP_MARK, clan["name"]),
        "💰 Казна: {}".format(", ".join(
            "{} {}".format(int(clan[r] or 0),
                            amount_word(r, clan[r] or 0, RESOURCE_NAMES.get(r, r).lower()))
            for r in needs)),
    ]
    if keep["build_code"]:
        tech = TECH_BY_CODE.get(keep["build_code"])
        left = max(0, int(keep["build_ready_at"]) - int(time.time()))
        if tech:
            lines.append("{} Идёт стройка: «{}» — осталось {}".format(
                KEEP_MARK, level_title(tech, int(keep["build_level"] or 1)),
                fmt_wait(left)))
    if not rows:
        lines.append("Ставить сейчас нечего: всё построено или ещё не изучено.")
    for tech, level in rows:
        cost = level_cost(tech, level)
        lines.append("  {} {} — {} · {}\n      {}".format(
            build_state(tech, keep, techs, built, clan), level_title(tech, level),
            build_cost_text(cost), fmt_wait(level_sec(tech, level)),
            level_effect(tech, level)))
        # Дело под замком говорит, чего именно не хватает: цена и казна стоят
        # рядом, но из одних замков не видно, что докупать, а отказ называет
        # недостачу только за кнопкой, которой при нехватке нет.
        lack = build_lack(tech, keep, techs, clan, built)
        if lack:
            lines.append("      {}".format(lack))
    kb = Keyboard(inline=True)
    if can_build(clan) and not keep["build_code"]:
        ready = [(t, lv) for t, lv in rows
                 if not build_problem(t, keep, techs, clan, built)]
        for i in range(0, len(ready), 2):
            row = kb.row()
            for tech, level in ready[i:i + 2]:
                row.add(Text("{} поставить {}".format(
                    KEEP_MARK, level_title(tech, level))))
    kb.row().add(Text("🏠 Главная")).add(Text("Назад"))
    await message.answer("\n".join(lines), keyboard=kb.get_json())
    await db.set_menu(player["vk_id"], "keep:build")


def _tech_costs(tech) -> set:
    """Все ресурсы, которых когда-либо просит это дело — для строки о казне."""
    out = set((tech.cost or {}).keys())
    for level in tech.levels:
        out |= set(level[0].keys())
    return out


def resolve_tech(text: str):
    """Дело по имени или коду — как игрок его написал.

    С подписи кнопки у ступени идёт уровень («Острог, 2 ур»), а в команде его
    обычно нет: хвост про уровень срезаем, иначе кнопка не найдёт своё дело.
    """
    text = (text or "").strip().lower()
    text = re.sub(r",\s*\d+\s*ур\.?$", "", text)
    text = re.sub(r"\s+\d+\s*ур\.?$", "", text).strip()
    if text in TECH_BY_CODE:
        return TECH_BY_CODE[text]
    for tech in KEEP_TECHS:
        if tech.title.lower() == text:
            return tech
    for tech in KEEP_TECHS:
        if tech.title.lower().startswith(text) and text:
            return tech
    return None


async def _donate(message, player, clan, keep, arg):
    """Вклад очков в Скрижаль: списываем у игрока, кладём в общий счёт."""
    cap = level_of(keep["level"]).vault
    have = int(float(player["science_points"] or 0))
    if arg in ("все", "всё"):
        amount = have
    elif arg.isdigit():
        amount = int(arg)
    else:
        amount = 0
    if amount <= 0:
        await message.answer("📜 Сколько очков нести?")
        return
    if not await db.spend_science_points(player["vk_id"], amount):
        await message.answer("📜 У тебя столько очков нет: есть {}.".format(have))
        return
    taken = await db.keep_contrib_add(clan["id"], player["vk_id"], amount, cap)
    if taken < amount:
        # Скрижаль полна: лишнее возвращаем владельцу, очки не сгорают.
        await db.add_science_points(player["vk_id"], amount - taken)
    if taken <= 0:
        await message.answer("📜 Скрижаль полна ({} очков).".format(cap))
        return
    line = "📜 В Скрижаль ушло {:.0f} очков — всего {} из {}.".format(
        taken, int(keep["science_points"] or 0) + int(taken), cap)
    if taken < amount:
        line += "\n   Больше не влезло: {:.0f} очков осталось у тебя.".format(amount - taken)
    await message.answer(line)


def _sentence(text: str) -> str:
    """Строка-итог с большой буквы и точкой на конце.

    Большую букву ставим сами, а не `capitalize()`: тот гасит заглавные внутри
    строки и «Скрижаль до 20000 очков» стал бы «скрижалью» — имя общего счёта
    пишется с большой в любой строке.
    """
    text = (text or "").strip()
    if text and text[0].islower():
        text = text[0].upper() + text[1:]
    return text if text.endswith(".") else text + "."


async def _research(message, player, clan, keep, tech):
    """Исследование в Скрижали: казначей, за очки, без ресурсов."""
    if not can_build(clan):
        await message.answer("📜 " + deny_text("treasury"))
        return
    if tech is None:
        await message.answer("📜 Такого дела в крепости нет: «крепость изучить <дело>».")
        return
    techs = await db.get_keep_techs(clan["id"])
    problem = tech_problem(tech, keep, techs)
    if problem:
        await message.answer("📜 {}".format(problem))
        return
    ok = await db.start_keep_research(clan["id"], tech.code, tech.sp,
                                      int(time.time()) + tech.sec)
    if not ok:
        await message.answer("📜 Исследование уже идёт или в Скрижали не хватило очков.")
        return
    await message.answer(
        "📜 Начато исследование: «{}» — {} очков из Скрижали, готово через {}.".format(
            tech.title, tech.sp, fmt_wait(tech.sec)))
    await notify_clan_members(
        clan["id"],
        "📜 Братчина начала исследование: «{}».".format(tech.title))


async def _build(message, player, clan, keep, tech):
    """Стройка: казначей, за ресурсы казны — только изучённое."""
    if not can_build(clan):
        await message.answer(KEEP_MARK + " " + deny_text("treasury"))
        return
    if tech is None:
        await message.answer("{} Такого дела в крепости нет: «крепость поставить <дело>»."
                             .format(KEEP_MARK))
        return
    techs = await db.get_keep_techs(clan["id"])
    built = await db.get_keep_built(clan["id"])
    problem = build_problem(tech, keep, techs, clan, built)
    if problem:
        await message.answer("{} {}".format(KEEP_MARK, problem))
        return
    level = next_level(tech, built)
    cost = level_cost(tech, level)
    sec = level_sec(tech, level)
    ok = await db.start_keep_build(clan["id"], tech.code, cost,
                                   int(time.time()) + sec, level)
    if not ok:
        await message.answer("{} Стройка уже идёт или в казне не хватило добра."
                             .format(KEEP_MARK))
        return
    await message.answer(
        "{} Начата стройка: «{}» — {} ушло из казны, готово через {}.\n"
        "   {}".format(KEEP_MARK, level_title(tech, level), build_cost_text(cost),
                       fmt_wait(sec), _sentence(level_effect(tech, level))))
    await notify_clan_members(
        clan["id"],
        "{} Братчина начала стройку: «{}» — {}".format(
            KEEP_MARK, level_title(tech, level),
            _sentence(level_effect(tech, level))))


async def found_keep(message, player, clan, name, x, y):
    """Ставит Заставу: имя и клетка от главы."""
    leader = await db.get_player(clan["leader_vk_id"])
    leader_x = leader["map_x"] if leader else None
    leader_y = leader["map_y"] if leader else None
    problem = await place_problem(x, y, leader_x, leader_y)
    if problem:
        await message.answer("📍 {}".format(problem))
        return False
    if not await db.create_keep(clan["id"], name, x, y, int(time.time())):
        await message.answer("{} У братчины уже есть крепость.".format(KEEP_MARK))
        return False
    await message.answer(
        "{} «{}» встала в ({}, {}) — {}. Город братчины «{}».\n"
        "📜 Скрижаль открыта.".format(KEEP_MARK, name, x, y,
                                        level_short(1), clan["name"]),
        keyboard=kb_keep().get_json())
    await db.set_menu(player["vk_id"], "keep")
    await notify_clan_members(
        clan["id"], "{} Братчина «{}» поставила крепость «{}» в ({}, {}): {}.".format(
            KEEP_MARK, clan["name"], name, x, y, level_short(1)))
    return True


async def handle_keep(message, player, raw):
    """Команды крепости: экран, основание, общий поход, вклад и строительство.

    Сюда же приходят чужие действия у карточной крепости — гостевые дела (дар,
    просьба места) проверяются раньше своих: они работают и без братчины, и
    живут в `screens/keep_foreign`.
    """
    command = (raw or "").strip()
    low = command.lower()
    from screens.keep_foreign import try_foreign_actions

    if await try_foreign_actions(message, player, command, low):
        return
    clan = await db.get_member_clan(player["vk_id"])
    if not clan:
        await message.answer("{} Крепость ставит братчина."
                             .format(KEEP_MARK))
        return
    keep = await db.get_keep(clan["id"])
    parts = command.split(None, 2)
    sub = parts[1].lower() if len(parts) > 1 else ""
    rest = parts[2] if len(parts) > 2 else ""
    if not keep:
        # Крепости нет: остаётся основать её (глава) или узнать об этом.
        if sub.startswith("основать") or not sub:
            if not can_found_keep(clan):
                await send_no_keep(message, player, clan)
                return
            await _founding(message, player, clan, rest)
            return
        await send_no_keep(message, player, clan)
        return
    # Подпись кнопки несёт метку впереди («🛡 Отправить гарнизон»), а команда —
    # слово «крепость ...»: разбираем оба порядка, иначе дело уйдёт в главный
    # экран крепости.
    if sub.startswith("отправ") and rest.strip().lower().startswith("гарнизон"):
        sub, rest = "гарнизон", "отправить"
    if sub in ("", "меню"):
        await send_keep(message, player, clan, keep)
    elif sub.startswith("скрижаль") or sub.startswith("вклад"):
        await send_keep_vault(message, player, clan, keep)
    elif sub.startswith("изуч"):
        tail = rest.strip()
        if not tail:
            await send_keep_vault(message, player, clan, keep)
        else:
            await _research(message, player, clan, keep, resolve_tech(tail))
    elif sub.startswith("стро") or sub.startswith("постав"):
        tail = rest.strip()
        if not tail:
            await send_keep_build(message, player, clan, keep)
        else:
            await _build(message, player, clan, keep, resolve_tech(tail))
    elif sub.startswith("внести") or sub.startswith("жертв"):
        await _donate(message, player, clan, keep, rest.strip().lower())
    elif sub.startswith("гарнизон"):
        # Гарнизон крепости: кто её держит и как послать своих (game/keep_war).
        if rest.strip().lower().startswith(("отправ", "посл")):
            # Состав тот же, что у подмоги городу: рать идёт маршем `reinforce`
            # и встаёт в крепости гарнизоном (game/resolve.station_garrison).
            from screens.attacks import show_reinforce_compose

            await show_reinforce_compose(message, player, int(keep["x"]),
                                         int(keep["y"]))
        else:
            await send_keep_garrison(message, player, clan, keep)
    elif sub.startswith("поход"):
        # Общий поход: цель похода дружина берёт от крепости (game.campaign).
        from screens.rally import start_campaign_input

        await start_campaign_input(message, player, clan)
    elif sub.startswith("основать"):
        await message.answer("{} Крепость у братчины уже есть: «{}».".format(
            KEEP_MARK, keep["name"]))
    elif sub.startswith("дела") or sub.startswith("строительство"):
        await send_keep_build(message, player, clan, keep)
    else:
        # Кнопка уровня — это и есть главный экран крепости.
        await send_keep(message, player, clan, keep)


async def _founding(message, player, clan, rest):
    """Разбор «основать <имя> [X Y]» и переход к вводу клетки."""
    rest = (rest or "").strip()
    # Кнопка «Основать Заставу» присылает само слово «Заставу» — это не имя.
    if rest.lower() in ("заставу", "застава", "крепость"):
        rest = ""
    coords = None
    tokens = rest.split()
    if len(tokens) >= 3 and tokens[-1].isdigit() and tokens[-2].isdigit():
        coords = (int(tokens[-2]), int(tokens[-1]))
        rest = " ".join(tokens[:-2])
    name, problem = valid_name(rest)
    if problem:
        await db.set_menu(player["vk_id"], "input:keep_found")
        if not rest:
            # Кнопка основания: имя ещё не названо — спрашиваем его и клетку.
            await message.answer("📝 Назови крепость и её клетку. Например: «Китеж 104 103».")
        else:
            await message.answer(
                "📝 {} Напиши имя и клетку заново. Например: «Китеж 104 103».".format(problem))
        return
    if coords:
        await found_keep(message, player, clan, name, coords[0], coords[1])
        return
    await message.answer(
        "📍 Напиши клетку для «{}». Например: «104 103».".format(name))
    await db.set_menu(player["vk_id"], "input:keep_coords:{}".format(name))


async def handle_found_input(message, player, raw):
    """Ответ на вопрос об имени крепости: «<имя> [X Y]»."""
    clan = await db.get_member_clan(player["vk_id"])
    if not clan:
        await db.set_menu(player["vk_id"], "keep")
        return
    await _founding(message, player, clan, raw)


async def handle_coords_input(message, player, name, raw):
    """Ответ на вопрос о клетке: «X Y» (в состоянии лежит имя крепости)."""
    clan = await db.get_member_clan(player["vk_id"])
    if not clan:
        await db.set_menu(player["vk_id"], "keep")
        return
    m = re.search(r"(\d{1,3})\D+(\d{1,3})", raw or "")
    if not m:
        if raw and raw.split() and raw.split()[-1].isdigit():
            await db.set_menu(player["vk_id"], "input:keep_coords:{} {}".format(
                name, raw.split()[-1]))
            await message.answer("📍 Нужны обе клетки: «X Y», например «104 103».")
            return
        await message.answer("📍 Напиши клетку так: «104 103».")
        return
    await found_keep(message, player, clan, name, int(m.group(1)), int(m.group(2)))
