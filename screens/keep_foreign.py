"""Чужая крепость: карточка на карте, дар караваном и просьба места.

Своя крепость — это `screens/keep.py` (Скрижаль, Стройка, основание). Здесь всё,
что смотрит чужой глаз:

* карточка чужой крепости — как у чужого города: путь, ступень, стена словом,
  засека — словом о подступах, кладовая оценкой и подмога в крепости, а кнопками
  — поход, дозор, подмога и дары;
* дар в казну братчины — караваном, а не мгновенной записью;
* просьба места — заявка уходит главе той братчины.

Своё и чужое разведено и по правилам: чужая крепость не показывает точной
прочности стены и точной казны (числа знает только своя братчина), а
отстроенные дела видны всем — прятать их было незачем.
"""

import re

from vkbottle import Keyboard, Text

import config
import db
from game.keep import KEEP_TECHS, keep_facts, level_short, tech_level, treasury_glance
from screens.common import fmt_wait
from screens.keep import KEEP_MARK

# Метки чужих действий в карточке крепости: за ними следит роутер.
GIFT_MARK = "🎁"
ASK_MARK = "✉️"

# Размеры дара — готовые кнопки: дарить братчине принято добром, а не мелочью.
GIFTS = (("wood", 500, "дерево"), ("stone", 500, "камень"),
         ("iron", 250, "железо"), ("gold", 500, "золото"))

# Кнопка чужой крепости: её знак, имя и клетка — «🏯 Преславль (46;46)».
FOREIGN_RE = re.compile(r"^{}\s*(.+?)\s*\((\d{{1,3}})\s*[;,/]\s*(\d{{1,3}})\)$"
                       .format(re.escape(KEEP_MARK)))


def _travel_line(player, x, y) -> str:
    """Сколько до крепости от города игрока — клетками и часами пути рати."""
    from game import worldmap

    px, py = player["map_x"], player["map_y"]
    if px is None or py is None:
        return ""
    dist = worldmap.distance(int(px), int(py), int(x), int(y))
    dur = worldmap.travel_seconds(int(px), int(py), int(x), int(y),
                                  config.MARCH_BASE_REINFORCE,
                                  config.MARCH_PER_DIST_REINFORCE)
    return "   {} кл. от твоего города · рать дойдёт за {}".format(
        dist, fmt_wait(dur))


def _map_frame(player):
    """Кадр карты, на котором игрок стоял: чтобы «Назад» вернул туда же."""
    menu = player.get("menu") or ""
    if menu.startswith("map:"):
        parts = menu.split(":")
        if len(parts) == 3 and parts[1].isdigit() and parts[2].isdigit():
            return (int(parts[1]), int(parts[2]))
    return None


def _foreign_coords(player):
    """Клетка чужой крепости из состояния экрана: «keep:foreign:X:Y[:map=…]»."""
    menu = player.get("menu") or ""
    if not menu.startswith("keep:foreign:"):
        return None
    parts = menu.split(":")
    if len(parts) < 4 or not parts[2].isdigit() or not parts[3].isdigit():
        return None
    return int(parts[2]), int(parts[3])


async def send_foreign_keep(message, player, x, y):
    """Карточка чужой крепости — как у чужого города: поход, дозор, подмога.

    Видно ступень, стену живой оценкой и подмогу, что стоит в крепости;
    кнопками — поход, разведка птицами, подмога и дар, что едет караваном.
    Точную прочность стены и точную казну не называет никто: числа знает
    только своя братчина.
    """
    keep = await db.get_keep_at(x, y)
    if not keep:
        await message.answer("{} Здесь крепости нет — видно, её сняли с карты."
                             .format(KEEP_MARK))
        return
    keep = dict(keep)
    clan = await db.get_member_clan(player["vk_id"])
    if clan is not None and int(clan["id"]) == int(keep["clan_id"]):
        # Своя крепость — свой экран: сюда смотрят на чужую.
        from screens.keep import send_keep

        await send_keep(message, player, clan, keep)
        return
    from game.wall import scout_line
    from screens.attacks import _city_help_block, keep_relation

    built = await db.get_keep_built(int(keep["clan_id"]))
    facts = keep_facts(keep, built)
    lines = [
        "{} «{}» ({},{}) — крепость братчины «{}».".format(
            KEEP_MARK, keep["name"], keep["x"], keep["y"],
            keep.get("clan_name") or "без имени"),
    ]
    travel = _travel_line(player, x, y)
    if travel:
        lines.append(travel)
    if await keep_relation(player, keep) == "war":
        lines.append("🔥 Война с братчиной «{}»".format(
            keep.get("clan_name") or "без имени"))
    lines.append("{} {}".format(KEEP_MARK, level_short(keep["level"])))
    # Стена — живой оценкой, как в докладе дозора: точные числа о чужой стене
    # в игре не называет никто.
    lines.append(scout_line(facts["wall"]) if facts["wall"]
                 else "{} Стены нет.".format(KEEP_MARK))
    # Засека — тем же словом, что и стена: гость знает, чем крепость держится,
    # а точных чисел об чужой обороне по-прежнему не называет никто.
    if facts["zaseka"]:
        lines.append(facts["zaseka"])
    clan_row = await db.get_clan(int(keep["clan_id"]))
    lines.append("💰 Кладовая: {}".format(
        treasury_glance(dict(clan_row) if clan_row else {})))
    # Кто стоит и кто идёт в крепость подмогой — то же, что видно у города.
    help_lines, _own_help = await _city_help_block(player, x, y)
    lines.extend(help_lines)
    done = [(t, tech_level(t, built)) for t in KEEP_TECHS
            if not t.raises and tech_level(t, built)]
    if done:
        lines.append("🏗 Здания:")
        for tech, level in done:
            lines.append("   {} {} ур.".format(tech.title, level))
    lines.append("")
    lines.append("Выбери действие:")
    kb = Keyboard()
    kb.row().add(Text("⚔ Атаковать {} {}".format(keep["x"], keep["y"])))
    kb.row().add(Text("👁 Разведать {} {}".format(keep["x"], keep["y"])))
    kb.row().add(Text("🛡 Подмога {} {}".format(keep["x"], keep["y"])))
    kb.row().add(Text("📦 Караван {} {}".format(keep["x"], keep["y"])))
    for i in range(0, len(GIFTS), 2):
        row = kb.row()
        for _resource, amount, title in GIFTS[i:i + 2]:
            row.add(Text("{} дар {} {}".format(GIFT_MARK, title, amount)))
    if clan is None:
        kb.row().add(Text("{} Просить места".format(ASK_MARK)))
    kb.row().add(Text("Назад"))
    await message.answer("\n".join(lines), keyboard=kb.get_json())
    vp = _map_frame(player)
    await db.set_menu(player["vk_id"], "keep:foreign:{}:{}{}".format(
        keep["x"], keep["y"], ":map={}:{}".format(*vp) if vp else ""))


async def handle_gift(message, player, args):
    """Дар чужой казне: гость снаряжает караван к крепости братчины.

    Путь один — тот, что у кнопки «📦 Караван» и у короткой «дани»: правила и
    дорога живут в `game.caravan`. Груз несут обозники (сколько надо — движок
    берёт из города сам), можно послать охрану, а добро доедет в казну
    братчины; что не влезет в кладовую — вернётся с обозом.
    """
    from game import caravan

    coords = _foreign_coords(player)
    if not coords:
        await message.answer("{} Дар не отправлен.".format(KEEP_MARK))
        return
    keep = await db.get_keep_at(*coords)
    if not keep:
        await message.answer("{} Здесь крепости больше нет.".format(KEEP_MARK))
        return
    cargo, army = caravan.split_pairs((args or "").split())
    if not cargo:
        await message.answer("{} Пиши так: «дар дерево 500» — возят золото,"
                             " дерево, еду, камень и железо.".format(KEEP_MARK))
        return
    _ok, answer = await caravan.send(player, keep["x"], keep["y"], cargo, army)
    await message.answer(answer)


async def handle_ask_place(message, player):
    """Просьба места: с чужой крепости заявка уходит тому, чья она."""
    from screens.clan import handle_clan_apply

    coords = _foreign_coords(player)
    if not coords:
        await message.answer("✉️ Заявка не отправлена.")
        return
    keep = await db.get_keep_at(*coords)
    if not keep:
        await message.answer("{} Здесь крепости больше нет.".format(KEEP_MARK))
        return
    await handle_clan_apply(message, player, keep["clan_name"] or "")


async def try_foreign_actions(message, player, command: str, low: str) -> bool:
    """Чужие дела у карточки крепости: они работают и без братчины.

    Возвращает True, если команда была чужим делом: своя крепость таких команд
    не знает, а гость с ними приходит прямо с карты.
    """
    foreign = FOREIGN_RE.match(command)
    if foreign:
        await send_foreign_keep(message, player,
                                int(foreign.group(2)), int(foreign.group(3)))
        return True
    if command.startswith(GIFT_MARK) or low.startswith("дар "):
        tail = command[len(GIFT_MARK):].strip() if command.startswith(GIFT_MARK) else command
        if tail.lower().startswith("дар"):
            tail = tail[3:].strip()
        await handle_gift(message, player, tail)
        return True
    if command.startswith(ASK_MARK) or low.lstrip("✉️ ").startswith("просить"):
        # Значок письма norm срезает до «✉ », поэтому смотрим и на слово.
        await handle_ask_place(message, player)
        return True
    if low.startswith("крепость осмотр"):
        # «крепость осмотреть X Y» — то же, что нажать её кнопку на карте:
        # чужие карточки открываются всем, не только членам братчины.
        match = re.search(r"(\d{1,3})\D+(\d{1,3})", command)
        if not match:
            await message.answer("📍 Нужны две клетки: «крепость осмотреть 107 105».")
            return True
        await send_foreign_keep(message, player, int(match.group(1)), int(match.group(2)))
        return True
    return False
