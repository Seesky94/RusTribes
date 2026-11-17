"""Общие помощники для экранов интерфейса.

Вынесено из монолитного main.py, чтобы модули screens/* могли переиспользовать
форматирование и клавиатуры без циклических импортов.
"""
from vkbottle import Keyboard, Text

import db
from game.textfmt import amount_word
from game.units import UNITS, UNIT_BY_CODE, ru_name as _ru_name

# Ширина строки в «экранных единицах»: эмодзи и символы-картинки — за два знака.
def _vwidth(s):
    w = 0
    for ch in s:
        o = ord(ch)
        w += 2 if (o >= 0x1F000 or 0x2300 <= o <= 0x27BF) else 1
    return w


def _visual_width(s):
    return _vwidth(s)


def two_column_block(left, right, gap=7):
    width = max((_vwidth(line) for line in left), default=0) + gap
    rows = max(len(left), len(right))
    lines = []
    for i in range(rows):
        l = left[i] if i < len(left) else ""
        r = right[i] if i < len(right) else ""
        pad = " " * max(1, width - _vwidth(l))
        lines.append((l + pad + r).rstrip() if not l else l + pad + r)
    return "\n".join(lines)


def ru_name(code, nation_units=None):
    return _ru_name(code, nation_units)


def split_army_local(army):
    from game.battle import split_army
    return split_army(army)

RES_TITLES = {
    "gold": "Золото", "wood": "Дерево",
    "grain": "Еда", "stone": "Камень",
    "iron": "Железо", "silver": "Серебро",
}
RES_ORDER = ["gold", "wood", "grain", "stone", "iron", "silver"]
EMOJI = {"gold": "💰", "wood": "🪵", "grain": "🌾",
         "stone": "🪨", "iron": "⛏", "silver": "⚪"}


def city_of(player):
    return player["city_name"] or "Новое городище"


def _as_dict(row):
    return dict(row) if row is not None and hasattr(row, "keys") else (row or {})


def army_lines(army: dict) -> list:
    """Войско по родам — по строке на род, в порядке списка найма.

    Тот же порядок, что в «Найме» и в сводке «Армии»: пехота, конница,
    стрелки, птицы, обоз, целители, жрецы. По алфавиту кодов рода шли вразнобой
    («Обозники, Жрецы, Конница…»), и состав приходилось перечитывать.
    """
    army = army or {}
    rows = ["{} ×{}".format(u.title, army[u.code]) for u in UNITS
            if army.get(u.code, 0) > 0]
    # Род вне списка (старая запись, чужой код) не теряется — идёт в конце.
    for code in sorted(k for k, n in army.items() if n > 0 and k not in _KNOWN_SLOTS):
        title = UNIT_BY_CODE[code].title if UNIT_BY_CODE.get(code) else code
        rows.append("{} ×{}".format(title, army[code]))
    return rows


def fmt_army(army: dict) -> str:
    """Короткое перечисление войска: «Пехота ×16, Обозники ×337» (только ненулевые)."""
    return ", ".join(army_lines(army))


_KNOWN_SLOTS = {u.code for u in UNITS}


def measures(head, rows, indent: str = "   ") -> list:
    """Сводка в едином стиле игры: одна мера — одна строка.

    У сводки (оборона города, дозор, гарнизон владения) всегда несколько мер:
    воины, мощь, место, срок, доход. Через « · » они уезжают вправо, и в
    мессенджере строка переносится сама — числа приходится собирать обратно.
    Здесь у каждой меры своя строка: `head` остаётся заголовком (или его нет
    вовсе), а дальше идёт «метка: значение» по строке на меру. Пустая мера
    строки не получает — нет числа, нет и строки.
    """
    out = [head] if head else []
    for label, value in rows:
        if value is None or value == "" or value == 0:
            continue
        out.append("{}{}".format(
            indent, "{}: {}".format(label, value) if label else str(value)))
    return out


def fmt_duration(sec):
    if sec >= 3600:
        return f"{sec // 3600} ч {(sec % 3600) // 60} мин"
    if sec >= 60:
        return f"{sec // 60} мин {sec % 60} с"
    return f"{sec} с"


def fmt_ago(sec):
    """Срок давности словами: «только что», «5 мин назад», «2 ч назад».

    `fmt_duration` отдаёт все части срока подряд — «2 ч 0 мин», «1 ч 5 мин»:
    для отсчёта пути это точно, а для доклада птиц — канцелярия. Здесь пустые
    части выброшены, а всё, что моложе минуты, — «только что»: дозор только
    вернулся, и мерить это секундами нечего.
    """
    sec = max(0, int(sec))
    if sec < 60:
        return "только что"
    mins = sec // 60
    if mins < 60:
        return "{} мин назад".format(mins)
    hours, mins = divmod(mins, 60)
    if hours < 24:
        return ("{} ч назад".format(hours) if not mins
                else "{} ч {} мин назад".format(hours, mins))
    days, hours = divmod(hours, 24)
    return ("{} д. назад".format(days) if not hours
            else "{} д. {} ч назад".format(days, hours))


def fmt_wait(sec):
    """Срок в днях, когда он измеряется днями: «3 д. 4 ч» вместо «76 ч 0 мин»."""
    sec = int(sec)
    if sec >= 86400:
        return f"{sec // 86400} д. {(sec % 86400) // 3600} ч"
    return fmt_duration(sec)


def fmt_cost(cost):
    """Цена словами: «150 дерева, 100 камня» — числительное с родительным.

    «150 дерево» и «1400 золото» стояли на каждой карточке стройки и найма:
    цена собиралась из именительного падежа. Единица остаётся именительной
    («1 дерево»), всё прочее берёт форму из общего словаря ресурсов.
    """
    parts = []
    for k, v in cost.items():
        title = RES_TITLES.get(k, k).lower()
        parts.append(f"{v} {amount_word(k, v, title)}")
    return ", ".join(parts)


def kb_main(reports=0):
    """Главная клавиатура: разделы игры.

    «🤝 Братчина» стоит здесь с 21.09 — общие дела братчины правят всей
    игрой (сборы, подмога, казна), и прятать их за «📋 Меню» было незачем.

    `reports` — сколько отчётов дня ждёт игрока (`reports_today`): тогда на
    кнопке дел стоит счёт, и видно, что там есть что разобрать, не заходя на
    экран. Сам отчёт остаётся внутри «Текущих дел»: цифра говорит о нём, а
    не о том, что в чате что-то новое.

    Строк экранов здесь нет: отчёты живут инлайн-кнопками на самом сообщении
    «Текущих дел» (`screens.tasks`), иначе шестая строка не помещалась на
    телефоне и последние разделы уезжали вниз.
    """
    tasks_label = ("⏳ Текущие дела ({})".format(int(reports)) if reports
                   else "⏳ Текущие дела")
    return (Keyboard()
        .add(Text("🏗 Строительство"))
        .add(Text("🏞 Владения")).row()
        .add(Text("⚔ Армия"))
        .add(Text("🗺 Карта")).row()
        .add(Text("📜 Исследования"))
        .add(Text("🛒 Рынок")).row()
        .add(Text("🤝 Братчина"))
        .add(Text("📋 Меню")).row()
        .add(Text("🏰 Город"))
        .add(Text(tasks_label)).get_json())


async def reports_today(vk_id) -> int:
    """Сколько отчётов дня есть за сегодня — для счёта на кнопке дел.

    Считаем виды, а не записи: отчёт дня — это раскопки и набеги, каждый
    своя кнопка, и три кургана за день всё равно один отчёт. Историю берём
    тем же окном, каким её читает экран «Текущих дел», чтобы цифра и кнопки
    на экране всегда говорили одно и то же.
    """
    from game import digest
    since = digest.day_start()
    kinds = {h.get("kind") for h in await db.get_history(int(vk_id), 50)
             if int(h.get("created_at") or 0) >= since}
    return sum(1 for kind in digest.HISTORY_KIND.values() if kind in kinds)


async def kb_main_for(player) -> str:
    """Главная клавиатура игрока — со счётом отчётов дня на кнопке дел."""
    return kb_main(await reports_today(player["vk_id"]))


def kb_menu():
    """«📋 Меню»: что не вынесено на главную клавиатуру."""
    return (Keyboard()
        .add(Text("ℹ Инфо")).add(Text("⚙ Настройки")).row()
        .add(Text("🏆 Списки")).add(Text("📜 Свитки")).row()
        .add(Text("⚡ Бонусы")).add(Text("📜 Вести")).row()
        .add(Text("📚 Поручения")).add(Text("🏅 Достижения")).row()
        .add(Text("🏳 Знамёна")).add(Text("🏠 Главная")).add(Text("Назад")).get_json())


def kb_tops():
    """Клавиатура подраздела «🏆 Списки»: четыре списка и назад в меню."""
    return (Keyboard()
        .add(Text("🏰 Города")).add(Text("⚔ Воеводы")).row()
        .add(Text("🤝 Братчины")).add(Text("🏅 Подвиги")).row()
        .add(Text("🏠 Главная")).add(Text("Назад")).get_json())


def kb_info():
    """«ℹ Инфо»: кнопка на каждый раздел справки.

    Подписи берутся из самих разделов (`screens.commands.INFO_SECTIONS`),
    и там же из них собираются алиасы кнопок — иначе кнопка и команда
    рано или поздно разъехались бы.
    """
    from screens.commands import INFO_SECTIONS
    kb = Keyboard()
    for i, (_key, label, _text) in enumerate(INFO_SECTIONS):
        if i and i % 2 == 0:
            kb.row()
        kb.add(Text(label))
    return (kb.row().add(Text("◀ Все разделы"))
            .row().add(Text("🏠 Главная")).add(Text("Назад")).get_json())


def kb_map_nav():
    return (Keyboard()
        .add(Text("⬅ влево")).add(Text("⬆ вверх")).add(Text("➡ вправо")).row()
        .add(Text("⬇ вниз")).add(Text("🏠 домой")).row()
        .add(Text("🔍 Исследовать")).add(Text("⛏ Курганы")).row()
        .add(Text("🗺 Походы")).add(Text("🏠 Главная")).add(Text("Назад")).get_json())


HERO_BTN_NAMES = ("Хотен", "Всеслав", "Горазд", "Высогор",
                  "Таислава", "Зареслав", "Торвальд", "Микула")


def kb_heroes():
    """Инлайн-клавиатура экрана «Дружина»: кнопка на каждого витязя.

    Кнопка открывает карточку витязя (информация, выкуп павшего).
    Навигация («⚔ Армия», «Назад») остаётся на обычной клавиатуре.
    """
    kb = Keyboard(inline=True)
    for i, name in enumerate(HERO_BTN_NAMES):
        if i % 4 == 0:
            kb.row()
        kb.add(Text("⚔ {}".format(name)))
    return kb.get_json()


def kb_hero_ransom():
    """Клавиатура карточки павшего витязя: только мгновенный выкуп."""
    return (Keyboard(inline=True)
        .add(Text("💫 Выкупить (12 💠)")).get_json())


def kb_hero_ransom_confirm():
    """Подтверждение выкупа: случайный тап не спишет серебро."""
    return (Keyboard(inline=True)
        .add(Text("✅ Да, выкупить")).row()
        .add(Text("🏠 Главная")).add(Text("Назад")).get_json())


def kb_settings():
    return (Keyboard().row().add(Text("👤 Сменить имя")).row()
        .add(Text("✏ Переименовать город")).row()
        .add(Text("📌 Перенести город — 15 серебра")).row()
        .add(Text("🛠 Техническое")).row()
        .add(Text("💥 Начать заново")).row()
        .add(Text("🏠 Главная")).add(Text("Назад")).get_json())


def kb_numbers(count):
    """Список цифрами: по пять в строке — столько VK пускает в ряд.

    По три в строке длинный список наук выходил за десять строк, и VK
    отклонял клавиатуру целиком: экран приходил без кнопок.
    """
    kb = Keyboard()
    for i in range(1, count + 1):
        if (i - 1) % 5 == 0:
            kb.row()
        kb.add(Text(str(i)))
    kb.row().add(Text("🏠 Главная")).add(Text("Назад"))
    return kb.get_json()


def kb_army_hub():
    """Раздел «Армия»: подменю — найм, гарнизоны, витязи. Так кнопок меньше,
    чем в прежней простыне из найма, роспуска и возврата гарнизонов сразу."""
    return (Keyboard()
        .row().add(Text("⚔ Найм")).add(Text("🏠 Гарнизоны"))
        .row().add(Text("⚔ Витязи"))
        .row().add(Text("🏠 Главная")).add(Text("Назад")).get_json())


def kb_hire_menu():
    """Экран «Найм»: кнопки подписаны родами — название видно сразу.

    Роспуск кнопками убран: он занимал клавиатуру вдвое и мешал найму. Теперь
    это текстовая команда «распустить <род> <число>» (род пишется как на
    кнопке или коротко: «птицы», «обоз», — см. «инфо»).
    """
    kb = Keyboard()
    for i, u in enumerate(UNITS):
        if i % 2 == 0:
            kb.row()
        kb.add(Text(u.title))
    kb.row().add(Text("🏠 Главная")).add(Text("Назад"))
    return kb.get_json()


def kb_garrisons(garrisons):
    """Экран «Гарнизоны»: возврат по кнопке на гарнизон (не больше трёх, чтобы
    клавиатура не разрослась), а при большем числе — одна кнопка «вернуть все»."""
    kb = Keyboard()
    if garrisons:
        if len(garrisons) <= 3:
            for g in garrisons:
                kb.row().add(Text("🏠 Вернуть гарнизон {} {}".format(g["x"], g["y"])))
        else:
            kb.row().add(Text("🏠 Вернуть все гарнизоны"))
    kb.row().add(Text("🏠 Главная")).add(Text("Назад"))
    return kb.get_json()


def kb_dismiss():
    return (Keyboard().row()
        .add(Text("все"))
        .add(Text("🏠 Главная")).add(Text("Назад")).get_json())


def kb_hire():
    return (Keyboard().row()
        .add(Text("Нанять 1"))
        .add(Text("Нанять 5"))
        .add(Text("Нанять 10")).row()
        .add(Text("🏠 Главная")).add(Text("Назад")).get_json())
