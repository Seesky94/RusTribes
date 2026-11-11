"""Замок братчины: ступени крепости, Скрижаль и общие дела.

Замок — общий город братчины. Ступени названы по-старому (Застава, Острог,
Рубленый город, Детинец, Кремль) — так и звались настоящие крепости, а
«замка» в древнерусском не было вовсе (и этим же словом у нас зовётся замо́к
единственного экземпляра бота — путать их не стоит).

Застава ставится сразу, главой: он даёт имя и клетку. Всё остальное —
дело братчины, и у него два счёта. Умы братчины — очки науки участников:
они ложатся в **Скрижаль** (общий счёт) и за них глава со старшинами
**исследуют** дело, открывая право строить. Само же добро — лес, камень,
железо и золото — берётся из **казны братчины**, и лишь потом начинается
стройка: исследование даёт право, казна даёт материал.

В Скрижаль очки несут только сами участники: там нет ни обмена, ни покупки — ум
братчины растёт умом её людей, и в этом весь смысл общего долгостроя (23.09).

Дела бывают двух родов:

* **ступени крепости** — каждая поднимает крепость на шаг и даёт ячейки под
  общие дела и потолок Скрижали;
* **общие дела (здания)** — их строят **поэтапно**: здание открывают один раз
  исследованием, а дальше возводят уровень за уровнем, и каждый уровень
  стоит своих ресурсов, своего времени и даёт своё. Так живёт и **Стена** —
  по той же логике, что городская: уровни, прочность и перки.

Ступень говорит только именем и тем, что она даёт делом (ячейки и потолок
Скрижали): пояснять игроку каждый шаг мы не берёмся. У зданий то же правило, а
место пояснений занимают уровни: что даёт следующий — то на экране и стоит.

Цена стройки — про общий долгострой, а не про вечернюю покупку (11.10). Замок
со всеми делами стоит около 2,4 млн добра, то есть примерно как четыре-пять
городов, отстроенных до конца (один город — 529 311), и Кремль требует кладовой
почти во всю её вместимость. Ни одно дело при этом не упирается в потолок
казначейства (140 000 на десятом «Складе»): стройка остаётся возможной, но
каждая ступень — месяцы сбора на всю братчину.
"""

from dataclasses import dataclass

from game import worldmap
from game.worldmap import KEEP_MARK


@dataclass(frozen=True)
class KeepLevel:
    level: int
    name: str
    cells: int          # сколько общих дел крепость может держать
    vault: int          # потолок Скрижали, очков


# Ступени. Прибавку к науке участникам ступень намеренно НЕ даёт (21.09 она
# снята): за науку братчины отвечает отдельное здание — «Книжная палата», и её
# уровни и есть тот баф, что раньше шёл от самой крепости. Так у ступени
# остаётся своя работа: место под дела и потолок Скрижали.
#
# Числа — про общий долгострой, а не про вечер: при десяти участниках по
# 15 очков в час (150/ч) до Кремля выходит около 159 000 очков и 44 суток
# сбора, то есть пара месяцев работы всей братчины; малая братчина из трёх
# человек дойдёт до Кремля за полгода, зато на Острог собирается за неделю.
# Добро идёт за очками тем же шагом: цена стройки ступени поднята 11.10 впятеро
# против первых чисел 21.09 (замер: весь замок был 417 048 — дешевле одного
# города), потому что стройка шла днями, а исследование — месяцами.
KEEP_LEVELS = {
    1: KeepLevel(1, "Застава", 0, 8000),
    2: KeepLevel(2, "Острог", 2, 20000),
    3: KeepLevel(3, "Рубленый город", 3, 48000),
    4: KeepLevel(4, "Детинец", 4, 100000),
    5: KeepLevel(5, "Кремль", 5, 160000),
}

MAX_LEVEL = 5


def level_of(level) -> KeepLevel:
    return KEEP_LEVELS.get(int(level or 1), KEEP_LEVELS[1])


def step_effect(level: int) -> str:
    """Что игрок получает со ступени — одной строкой: ячейки и потолок.

    Числа берутся у самой ступени (`KEEP_LEVELS`), а не повторяются в тексте:
    хвост «новая ступень и первая ячейка общих дел» снят 11.10 — он объяснял,
    что такое ступень, вместо того чтобы сказать, что с неё будет, — а
    «общими делами» здания зовут только в коде: игроку они «Здания».
    """
    info = level_of(level)
    rows = []
    if info.cells:
        rows.append("ячейки под здания")
    rows.append("Скрижаль до {} очков".format(info.vault))
    return " и ".join(rows)


@dataclass(frozen=True)
class KeepTech:
    code: str
    title: str
    effect: str
    sp: int             # цена исследования в очках Скрижали
    sec: int            # срок исследования
    need_level: int     # с какой ступени крепости доступно
    raises: int         # какую ступень крепости ставит (0 — здание)
    cell: bool          # занимает ли ячейку общих дел
    cost: dict          # ступени: цена стройки ресурсами казны
    build_sec: int      # ступени: срок стройки
    levels: tuple = ()  # здания: ((cost, sec, perk-text), …) по уровням


def build_cost_text(cost) -> str:
    """Цена стройки обычными словами: «1200 дерева, 900 камня»."""
    from game.market import RESOURCE_NAMES
    from game.textfmt import amount_word

    return ", ".join(
        "{} {}".format(int(v), amount_word(r, v, RESOURCE_NAMES.get(r, r).lower()))
        for r, v in sorted(cost.items(), key=lambda kv: -kv[1]))


def enough_resources(clan, cost) -> bool:
    """Хватает ли казны на стройку."""
    return all(int(clan[r] or 0) >= int(v) for r, v in cost.items())


def lack_text(clan, cost) -> str:
    """Чего не хватает в казне — только недостающее и по имени ресурса."""
    from game.market import RESOURCE_NAMES
    from game.textfmt import amount_word

    lack = ["{} {}".format(int(v - int(clan[r] or 0)),
                           amount_word(r, v, RESOURCE_NAMES.get(r, r).lower()))
            for r, v in sorted(cost.items(), key=lambda kv: -kv[1])
            if int(clan[r] or 0) < int(v)]
    return ", ".join(lack)


# Цена и срок уровня крепостной стены — своё; прочность и имя берём у общей
# стены (game.wall), чтобы числа не разъезжались с боем и с городской стеной.
_STENA_WORK = (
    ({"wood": 6000, "stone": 3000}, 3600),
    ({"wood": 8000, "stone": 4000}, 5400),
    ({"wood": 11000, "stone": 5500}, 7200),
    ({"wood": 14500, "stone": 7500}, 10800),
    ({"wood": 19500, "stone": 10000}, 14400),
    ({"wood": 26500, "stone": 13500}, 18000),
    ({"wood": 35500, "stone": 18000}, 21600),
    ({"wood": 48000, "stone": 24500}, 28800),
    ({"wood": 65000, "stone": 33000}, 36000),
    ({"wood": 90000, "stone": 44500}, 43200),
)


# Казна братчины не бездонна: её потолок задаёт «Склад». Без него в кладовую
# влезает 20 000 каждого ресурса — меньше, чем стоит первая же ступень в 6000
# очков, поэтому склад и стоит первым делом Заставы. Поднятый до конца, он
# вмещает больше, чем амбары города (там максимум 90 000, с «Житницей» —
# 108 000):
# братчина копит на общий город, а не на один двор.
CLAN_STORE_BASE = 20_000
CLAN_STORE_PER_LEVEL = 12_000
SKLAD_LEVELS = 10


def store_line(cap) -> str:
    """Вместимость кладовой строкой уровня: «Склад 3 ур. — вместимость 56000»."""
    return "вместимость {}".format(int(cap))


def _hundreds(value: float) -> int:
    """Округлить цену до сотни — числа в игре читаются, а не считаются."""
    return int(value // 100) * 100


def _sklad_levels() -> tuple:
    """Уровни склада: каждый поднимает потолок казны на свой шаг.

    Склад — единственное здание дешёвой лесенки: без него казне негде держать
    добро на ступени, и растёт он десятью уровнями. Начать с 4000 дерева и
    3000 камня и множить на 1.45 — то же, что у остальных дел, впятеро против
    первых чисел 21.09.
    """
    out = []
    for step in range(1, SKLAD_LEVELS + 1):
        cost = {"wood": _hundreds(4000 * 1.45 ** (step - 1)),
                "stone": _hundreds(3000 * 1.45 ** (step - 1))}
        sec = 3600 + (step - 1) * 5400
        out.append((cost, sec,
                    store_line(CLAN_STORE_BASE + step * CLAN_STORE_PER_LEVEL)))
    return tuple(out)


def _stena_levels() -> tuple:
    """Уровни крепостной стены: имя и прочность — у общей стены (game.wall).

    Точных чисел чужому не видно и без особых правил: о чужой стене говорит
    дозор — словом (`game.wall.scout_line`), а карточка чужой крепости берёт
    то же слово из `keep_facts`.
    """
    from game.wall import level_name, wall_hp

    out = []
    for step, (cost, sec) in enumerate(_STENA_WORK, 1):
        text = "{} — прочность {}".format(level_name(step) or "Стена", wall_hp(step))
        out.append((cost, sec, text))
    return tuple(out)


# Дерево дел. Порядок — порядок кнопок: сперва ступени, потом здания.
KEEP_TECHS = [
    KeepTech("keep2", "Острог", step_effect(2),
             6000, 48 * 3600, 1, 2, False,
             {"wood": 7500, "stone": 4500, "iron": 2000}, 6 * 3600),
    KeepTech("keep3", "Рубленый город", step_effect(3),
             18000, 96 * 3600, 2, 3, False,
             {"wood": 20000, "stone": 22500, "iron": 10000, "gold": 15000}, 18 * 3600),
    KeepTech("keep4", "Детинец", step_effect(4),
             45000, 168 * 3600, 3, 4, False,
             {"wood": 45000, "stone": 60000, "iron": 25000, "gold": 35000}, 36 * 3600),
    KeepTech("keep5", "Кремль", step_effect(5),
             90000, 240 * 3600, 4, 5, False,
             {"wood": 90000, "stone": 120000, "iron": 50000, "gold": 75000}, 60 * 3600),
    # Стена — первое, что встаёт вокруг Заставы, и растёт она десятью уровнями.
    # Это та же стена, что и городская (`game.wall`): у неё одна прочность и
    # одни перки уровня, поэтому защитники крепости держатся под ней ровно так
    # же, как защитники города: у неё одна мера прочности и одни перки уровня.
    KeepTech("stena", "Стена", "прочность крепостной стены",
             3500, 24 * 3600, 1, 0, False, {}, 0,
             _stena_levels()),
    # Склад — то, из-за чего у казны вообще есть потолок, и первое дело
    # Заставы: исследование стоит 1000 очков, ячейку он не занимает (сундуки
    # стоят у тына, а не в тереме), а без него вместимость кладовой 20 000 каждого.
    KeepTech("sklad", "Склад", "вместимость казны братчины",
             1000, 3600, 1, 0, False, {}, 0, _sklad_levels()),
    KeepTech("knizhnaya_palata", "Книжная палата", "наука братчины",
             4000, 36 * 3600, 2, 0, True, {}, 0,
             (({"wood": 7500, "stone": 4000, "gold": 2000}, 28800, "наука братчины +5%"),
              ({"wood": 13500, "stone": 7200, "gold": 3600}, 43200, "наука братчины +10%"),
              ({"wood": 24300, "stone": 12960, "gold": 6480}, 57600, "наука братчины +15%"))),
    KeepTech("trakt", "Тракт", "походы участников быстрее",
             6000, 48 * 3600, 2, 0, True, {}, 0,
             (({"wood": 10000, "iron": 3000}, 21600, "походы быстрее на 3%"),
              ({"wood": 16000, "iron": 4800}, 32400, "походы быстрее на 6%"),
              ({"wood": 25500, "iron": 7700}, 43200, "походы быстрее на 9%"),
              ({"wood": 41000, "iron": 12300}, 54000, "походы быстрее на 12%"),
              ({"wood": 65500, "iron": 19700}, 64800, "походы быстрее на 15%"))),
    KeepTech("storozhevaya_cherta", "Сторожевая черта", "дозор братчины",
             9000, 60 * 3600, 3, 0, True, {}, 0,
             (({"wood": 9000, "stone": 6000, "iron": 2500}, 43200,
               "дозор братчины видит чужие рати на четверть дальше"),
              ({"wood": 16200, "stone": 10800, "iron": 4500}, 64800,
               "дозор братчины видит чужие рати вдвое дальше"),
              ({"wood": 29150, "stone": 19450, "iron": 8100}, 86400,
               "дозор братчины видит чужие рати втрое дальше"))),
    # Засека и Торговый двор — две ячейки, что простаивали: у Кремля их пять,
    # а дел, что их занимают, было три. Засека встаёт с Рубленого города,
    # торговый двор — с Детинца; на Рубленом их четыре на три ячейки, и братчина
    # выбирает, что ей важнее. Засека держит подступы (оборона гарнизона) и
    # считает чужую рать вернее — она и стоит там, где рать видно с вала;
    # торговый двор собирает с торга участников в казну — добро на ступени.
    KeepTech("zaseka", "Засека", "оборона крепости и весть о рати",
             7000, 60 * 3600, 3, 0, True, {}, 0,
             (({"wood": 12000, "stone": 8000, "iron": 4000}, 57600,
               "оборона крепости +10%, весть о рати вернее на четверть"),
              ({"wood": 20000, "stone": 13000, "iron": 6500}, 86400,
               "оборона крепости +20%, весть о рати вдвое вернее"),
              ({"wood": 32000, "stone": 21000, "iron": 10500}, 115200,
               "оборона крепости +30%, весть о рати вчетверо вернее"))),
    KeepTech("torgovy_dvor", "Торговый двор", "пошлина с торга в казну",
             8000, 72 * 3600, 4, 0, True, {}, 0,
             (({"wood": 15000, "stone": 10000, "gold": 8000}, 86400,
               "в казну: 20 золота, 15 дерева, 10 камня, 5 железа в час"),
              ({"wood": 26000, "stone": 17000, "gold": 14000}, 129600,
               "в казну: 40 золота, 30 дерева, 20 камня, 10 железа в час"),
              ({"wood": 44000, "stone": 29000, "gold": 24000}, 172800,
               "в казну: 70 золота, 50 дерева, 35 камня, 18 железа в час"))),
    # Волы — пахотные поля за крепостью: единственный дом, что несёт добро
    # в казну ежечасно и сам по себе, а не через участников. Братчине с
    # малым числом народу и малым торгом поля дают тот же стартовый порог:
    # лес и зерно, из которых строятся ступени.
    KeepTech("voly", "Волы", "добро из пашни в казну",
             3000, 24 * 3600, 2, 0, True, {}, 0,
             (({"wood": 5000, "grain": 8000}, 43200,
               "в казну: 25 дерева, 40 зерна в час"),
              ({"wood": 9000, "grain": 14000}, 64800,
               "в казну: 45 дерева, 70 зерна в час"),
              ({"wood": 16000, "grain": 24000}, 86400,
               "в казну: 75 дерева, 110 зерна в час"))),
    # Ратный двор — место, где дружина учится биться одной ратью, а не
    # каждым по-своему. Он встаёт на ячейку и усиливает именно ратный сбор
    # братчины (и общий поход из крепости), а не одиночный: совместный бой
    # и есть то, ради чего стоит держать дружину.
    KeepTech("ratny_dvor", "Ратный двор", "ратный сбор братчины бьёт крепче",
             4000, 36 * 3600, 2, 0, True, {}, 0,
             (({"wood": 4000, "stone": 6000, "gold": 3500, "iron": 2000}, 43200,
               "ратный сбор братчины бьётся крепче на 10%"),
              ({"wood": 8000, "stone": 12000, "gold": 7000, "iron": 4500}, 64800,
               "ратный сбор братчины бьётся крепче на 20%"),
              ({"wood": 14000, "stone": 20000, "gold": 12000, "iron": 8000}, 86400,
               "ратный сбор братчины бьётся крепче на 30%"))),
]

TECH_BY_CODE = {t.code: t for t in KEEP_TECHS}

# Кладовая братчины на чужой глаз: дозор видит возы и сундуки, но не накладные,
# поэтому казна называется словом — как амбары чужого города.
TREASURY_GLANCE = ((15000, "бедно"), (60000, "средне"), (None, "богато"))

# Штурм крепости: сколько кладовой увозят с собой и чем заняты свои рати.
KEEP_LOOT_SHARE = 0.30

NAME_LIMIT = 24
# Крепость ставят не дальше этого от города главы: иначе братчина держит
# общий город на другом краю мира, а «общий» он тогда только на словах.
MAX_DIST_FROM_LEADER = 50
# Не ближе этого к чужой крепости — как и городам между собой.
MIN_KEEP_DIST = 6

NAME_HINTS = ("название", "назвать", "основать", "заложить", "крепость", "заставу")


def valid_name(name: str):
    """Имя крепости или причина отказа. Возвращает (имя, причина)."""
    name = " ".join((name or "").split())
    if len(name) < 2:
        return None, "Имя коротко. Напиши хотя бы две буквы."
    if len(name) > NAME_LIMIT:
        name = name[:NAME_LIMIT]
    low = name.lower()
    if any(h in low for h in NAME_HINTS):
        return None, "Это подсказка бота, а не имя. Назови крепость по-своему."
    return name, None


async def place_problem(x: int, y: int, leader_x, leader_y):
    """Можно ли ставить крепость в этой клетке. Возвращает текст отказа или None.

    Мир занят плотно: города, владения, лагеря ватаг и чужие крепости. Отказ
    всегда говорит, что именно нашлось в клетке, — иначе игрок посылает ту же
    клетку снова.
    """
    import db

    if x is None or y is None:
        return "Нужны две клетки: «крепость основать <имя> 104 103»."
    size = worldmap.SIZE
    if not (1 <= x <= size - 2 and 1 <= y <= size - 2):
        return "За краем карты не селятся: клетки от 1 до {}.".format(size - 2)
    if worldmap.is_special_cell(x, y):
        return "Здесь особая клетка мира. Ставь крепость рядом."
    if worldmap.terrain_base(worldmap.terrain_at(x, y)) == "💧":
        return "Здесь вода. Крепости не встать."
    if leader_x is not None and leader_y is not None:
        dist = worldmap.distance(int(leader_x), int(leader_y), x, y)
        if dist > MAX_DIST_FROM_LEADER:
            return "Далеко от твоего города: {} кл., можно не дальше {}.".format(
                dist, MAX_DIST_FROM_LEADER)
    city = await db.get_city_at(x, y)
    if city:
        return "Здесь город — «{}».".format(city["city_name"] or "без имени")
    if (x, y) in await db.get_occupied_world_cells():
        return "Клетка занята владением или лагерем ватаги."
    for keep in await db.get_all_keeps():
        if (int(keep["x"]), int(keep["y"])) == (x, y):
            return "Здесь уже стоит крепость братчины «{}».".format(keep["name"])
        dist = worldmap.distance(int(keep["x"]), int(keep["y"]), x, y)
        if dist < MIN_KEEP_DIST:
            return "Слишком близко к крепости «{}»: {} кл., нужно не меньше {}.".format(
                keep["name"], dist, MIN_KEEP_DIST)
    return None


# --- меры дела: что построено и что из этого идёт в дело -------------------

def works_built(built) -> dict:
    """Отстроенные здания как {код: уровень}: принимаем и словарь, и набор кодов."""
    if not built:
        return {}
    if isinstance(built, dict):
        return {code: int(lvl or 0) for code, lvl in built.items()}
    return {code: 1 for code in built}


def tech_level(tech: KeepTech, built) -> int:
    """Уровень отстроенного здания (у ступени — 0: ступень живёт в clan_keeps)."""
    if tech.raises:
        return 0
    return int(works_built(built).get(tech.code, 0))


def next_level(tech: KeepTech, built) -> int:
    """Какой уровень строить следующим: у ступени — её номер, у здания — +1."""
    if tech.raises:
        return int(tech.raises)
    return tech_level(tech, built) + 1


def max_level_of(tech: KeepTech) -> int:
    return len(tech.levels) if tech.levels else 1


def level_cost(tech: KeepTech, level: int) -> dict:
    """Цена уровня: у ступени одна, у здания — своя ступенька лесенки."""
    if not tech.levels:
        return dict(tech.cost)
    step = max(1, min(int(level), len(tech.levels)))
    return dict(tech.levels[step - 1][0])


def level_sec(tech: KeepTech, level: int) -> int:
    if not tech.levels:
        return int(tech.build_sec)
    step = max(1, min(int(level), len(tech.levels)))
    return int(tech.levels[step - 1][1])


def level_effect(tech: KeepTech, level: int) -> str:
    """Что даст именно этот уровень — одной строкой."""
    if not tech.levels:
        return tech.effect
    step = max(1, min(int(level), len(tech.levels)))
    return tech.levels[step - 1][2]


def level_title(tech: KeepTech, level: int) -> str:
    """Подпись работы: у ступени — «Острог, 2 ур», у здания — «Стена, 3 ур»."""
    if tech.raises:
        return level_short(tech.raises)
    return "{}, {} ур".format(tech.title, int(level))


def wall_level(built) -> int:
    """Уровень крепостной стены — та же мера, что и у городской."""
    return tech_level(TECH_BY_CODE["stena"], built)


def keep_facts(keep, built) -> dict:
    """Что говорит о крепости её стена и её подступы.

    Прочность и слово о стене берём у общей стены (`game.wall`): крепостная
    стена — та же стена, что и городская, только вокруг братчиной стоянки.
    Точные числа видит своя братчина, а чужому глаз даёт слово («на вид
    крепкая»); про засеку — тем же словом (`zaseka_line`), потому что она
    держит крепость не меньше стены.
    """
    from game.wall import wall_glance, wall_hp

    wall = wall_level(built)
    hp = wall_hp(wall)
    return {
        "wall": wall,
        "hp": hp,
        "glance": wall_glance(hp) or "без стены",
        "zaseka": zaseka_line(built),
        "ratny": ("Ратный двор {} ур. — дружина тренилась.".format(tech_level(TECH_BY_CODE["ratny_dvor"], built)))
        if tech_level(TECH_BY_CODE["ratny_dvor"], built) else "",
    }


def treasury_glance(clan) -> str:
    """Кладовая братчины на чужой глаз — словом, как амбары чужого города."""
    total = sum(int((clan or {}).get(r) or 0) for r in ("gold", "wood", "grain", "stone", "iron"))
    for limit, word in TREASURY_GLANCE:
        if limit is None or total <= limit:
            return word
    return TREASURY_GLANCE[-1][1]


# --- бонусы: наука, дозор и тракт ------------------------------------------

def clan_store_cap(built) -> int:
    """Вместимость казны братчины на каждый ресурс — со «Складом».

    Один и тот же счёт и на показе, и на письме в казну: пока потолок считался
    только на экране, казна копила без предела, и в живой братчине лежало
    17 520 золота — больше, чем стоят три ступени вместе взятые.
    """
    return CLAN_STORE_BASE + CLAN_STORE_PER_LEVEL * tech_level(
        TECH_BY_CODE["sklad"], built)


def science_bonus(built) -> float:
    """Наука братчины: 5% за уровень Книжной палаты."""
    return 0.05 * tech_level(TECH_BY_CODE["knizhnaya_palata"], built)


def recon_bonus(built) -> float:
    """Сторожевая черта: во сколько раз дальше дозор братчины."""
    return 1.0 + 0.25 * tech_level(TECH_BY_CODE["storozhevaya_cherta"], built)


def march_bonus(built) -> float:
    """Тракт: насколько быстрее идут походы участников братчины."""
    return 0.03 * tech_level(TECH_BY_CODE["trakt"], built)


# Засека: прибавка к обороне за уровень и во сколько раз вернее весть о рати,
# идущей на крепость (0 — засеки нет). Оборона идёт в бой (`game/keep_war`),
# а весть — в её доклад: чужую рать видно с вала, и счёт её там вернее.
ZASEKA_DEFENSE = 0.10
ZASEKA_INTEL = (1.0, 0.75, 0.5, 0.25)

# Засека на чужой глаз — словом, как стена: подступы видно издали, а сколько
# за ними обороны, не скажет никто (числа знает только своя братчина).
ZASEKA_GLANCE = ("подступы прикрыты", "подступы в завалах",
                 "подступы в сплошных завалах")

# Торговый двор: что приносит в казну каждый участник за час, по уровням.
# Пошлина идёт в общий счёт братчины, а не в руки торгующему, и упирается
# в ту же кладовую («Склад»): что не влезло — того братчина не получила.
TRADE_INCOME = {
    0: {},
    1: {"gold": 20, "wood": 15, "stone": 10, "iron": 5},
    2: {"gold": 40, "wood": 30, "stone": 20, "iron": 10},
    3: {"gold": 70, "wood": 50, "stone": 35, "iron": 18},
}


def zaseka_defense(built) -> float:
    """Засека: прибавка к обороне гарнизона, что стоит в крепости (доля)."""
    return ZASEKA_DEFENSE * tech_level(TECH_BY_CODE["zaseka"], built)


def zaseka_intel(built) -> float:
    """Засека: во сколько раз вернее весть о рати, идущей на крепость."""
    level = min(len(ZASEKA_INTEL) - 1, tech_level(TECH_BY_CODE["zaseka"], built))
    return ZASEKA_INTEL[level]


def zaseka_glance(built) -> str:
    """Засека словом: что видно про подступы к крепости (пусто — засеки нет)."""
    level = tech_level(TECH_BY_CODE["zaseka"], built)
    if level <= 0:
        return ""
    return ZASEKA_GLANCE[min(level, len(ZASEKA_GLANCE)) - 1]


def zaseka_line(built) -> str:
    """Строка дозора о засеке: «🌿 Засека 2 ур. — подступы в завалах».

    Одна и та же строка идёт в докладе дозора, в карточке чужой крепости и в
    вести о выходе рати: засека держит крепость так же, как стена, и узнать о
    ней надо до боя, а не по потерям. Точных чисел о чужих делах не называет
    никто — поэтому здесь слово, а не проценты.
    """
    level = tech_level(TECH_BY_CODE["zaseka"], built)
    if level <= 0:
        return ""
    return "🌿 Засека {} ур. — {}.".format(level, zaseka_glance(built))


def trade_income(built) -> dict:
    """Торговый двор: что приносит в казну братчины каждый участник за час."""
    level = min(len(TRADE_INCOME) - 1, tech_level(TECH_BY_CODE["torgovy_dvor"], built))
    return dict(TRADE_INCOME[level])


# Волы: что приносит пашня в казну братчины каждый час, по уровням.
# В отличие от торгового двора — одна заявка на крепость, а не на
# участника: поля кормят всех братчинников одинаково.
VOLY_INCOME = {
    0: {},
    1: {"wood": 25, "grain": 40},
    2: {"wood": 45, "grain": 70},
    3: {"wood": 75, "grain": 110},
}


def voly_income(built) -> dict:
    """Волы: что приносит крепость в свою казну каждый час."""
    level = min(len(VOLY_INCOME) - 1, tech_level(TECH_BY_CODE["voly"], built))
    return dict(VOLY_INCOME[level])


# Ратный двор: во сколько раз крепче бьётся ратный сбор братчины. Доли дружины
# сходятся — и бьёт уже одна рать, а не каждый по-своему. Выгода растёт с
# уровнем, как и у остальных дел: мекует согаков, а не проценты на бумаге.
RATNY_POWER = (0.0, 0.10, 0.20, 0.30)


def rally_power_mult(built) -> float:
    """Ратный двор: множитель к силе ратного сбора братчины."""
    level = min(len(RATNY_POWER) - 1, tech_level(TECH_BY_CODE["ratny_dvor"], built))
    return 1.0 + RATNY_POWER[level]


# --- проверки: можно ли браться --------------------------------------------

def cells_busy(techs) -> int:
    """Сколько ячеек занято: отстроенное и уже изученное ждёт своей стройки."""
    return sum(1 for t in KEEP_TECHS if t.cell and t.code in set(techs or ()))


def tech_problem(tech: KeepTech, keep, techs) -> str:
    """Можно ли взяться за это исследование. Текст отказа или None."""
    techs = set(techs or ())
    level = int(keep["level"] or 1)
    if tech.code in techs:
        return "«{}» уже открыто.".format(tech.title)
    if keep["tech_code"]:
        return "Исследование уже идёт."
    if tech.raises:
        if tech.raises != level + 1:
            return "Сначала поставь «{}».".format(level_of(tech.raises - 1).name)
    elif level < tech.need_level:
        return "Нужна ступень «{}».".format(level_of(tech.need_level).name)
    if tech.cell and cells_busy(techs) >= level_of(level).cells:
        return "В крепости нет свободной ячейки."
    if float(keep["science_points"] or 0) < tech.sp:
        return "В Скрижали {} из {} очков.".format(
            int(keep["science_points"] or 0), tech.sp)
    return None


def build_problem(tech: KeepTech, keep, techs, clan, built) -> str:
    """Можно ли ставить эту работу (постройку) сейчас. Отказ или None."""
    techs = set(techs or ())
    level = int(keep["level"] or 1)
    if tech.code not in techs:
        return "«{}» ещё не изучено.".format(tech.title)
    if tech.raises and tech.raises <= level:
        return "Эта ступень уже стоит."
    if not tech.raises and tech_level(tech, built) >= max_level_of(tech):
        return "«{}» отстроено до конца.".format(tech.title)
    if keep["build_code"]:
        return "Стройка уже идёт."
    if tech.cell and cells_busy(techs) > level_of(level).cells:
        return "В крепости нет свободной ячейки."
    cost = level_cost(tech, next_level(tech, built))
    if clan is not None and not enough_resources(clan, cost):
        return "Казна не потянет: не хватает {}.".format(lack_text(clan, cost))
    return None


def build_lack(tech: KeepTech, keep, techs, clan, built) -> str:
    """Чего делу не хватает прямо сейчас — коротко, как говорят в списке.

    `build_problem` говорит целым отказом, но стоит за кнопкой «🏯 поставить»,
    а при нехватке кнопки нет вовсе: экран из одних замков читается как
    «стройка недоступна» без причины (так и вышло 13.10 в живой братчине —
    казна 3583 дерева против 7500 на Острог). Порядок проверок и счёт ячейки
    те же, что в `build_problem`, — повторяем словами, а не числами.
    """
    techs = set(techs or ())
    if keep["build_code"]:
        return ""          # об идущей стройке сказано строкой над списком
    if tech.cell and cells_busy(techs) > level_of(int(keep["level"] or 1)).cells:
        return "Нет свободной ячейки"
    cost = level_cost(tech, next_level(tech, built))
    if clan is not None and not enough_resources(clan, cost):
        return "Не хватает: {}".format(lack_text(clan, cost))
    return ""


def research_done_text(code: str) -> str:
    """Весть о закрытом исследовании: право строить получено."""
    tech = TECH_BY_CODE.get(code)
    if tech is None:
        return ""
    return "📜 Открыто: «{}» — {}.".format(tech.title, tech.effect)


def done_text(code: str, level: int) -> str:
    """Весть о завершённой стройке — одна на свип и на экран."""
    tech = TECH_BY_CODE.get(code)
    if tech is None:
        return ""
    if tech.raises:
        return "{} Крепость поднялась: {}.".format(KEEP_MARK, level_short(level))
    return "{} Отстроено: «{}» — {}.".format(KEEP_MARK, tech.title,
                                                level_effect(tech, level))


def level_short(level) -> str:
    """Имя ступени с уровнем: «Застава, 1 ур» — точку ставит тот, кто зовёт."""
    info = level_of(level)
    return "{}, {} ур".format(info.name, info.level)


def level_gives(level) -> list:
    """Что даёт ступень — по строке на меру, как в остальных сводках игры."""
    info = level_of(level)
    rows = []
    if info.cells:
        rows.append("Ячеек под здания: {}".format(info.cells))
    rows.append("Вместимость Скрижали: {} очков".format(info.vault))
    return rows
