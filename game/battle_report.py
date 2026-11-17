# -*- coding: utf-8 -*-
"""Летопись боя: как сеча рассказывается игроку.

Числа боя считает движок (`game/battle.py`), а здесь из них собирается то, что
игрок читает: карточка боя, разбор и отчёты атакующему и защитнику. Разделение
появилось не ради красоты: в одном файле лежало 2366 строк, и правка любой
формулировки шла через чтение механики, а правка числа — через тексты.

Имена остаются доступны и по старому пути (`game.battle.format_for_attacker`):
экраны и проверки берут их оттуда, и переписывать больше сотни мест ради
переезда смысла нет.
"""
import random
from math import ceil

from game.textfmt import headed, plural
from game.units import combat_count, deployment, ru_name

RES_NAMES = {"gold": "золото", "wood": "дерево", "grain": "еда", "stone": "камень", "iron": "железо", "silver": "серебро"}


def _pick_seq(*options):
    """Случайный вариант из набора равнозначных художественных формулировок."""
    return options[random.randrange(len(options))]


def _is_undefended(report: dict) -> bool:
    """Город без защитников: power_d == 0 и ни одного хода боя.

    Нужен обеим половинам: летопись по нему выбирает слова, а движок
    (resolve_pvp) — считать ли бой состоявшимся.
    """
    return report["won"] and round(report.get("power_d", 0)) == 0 and not report.get("turns")


# Пары секторов, которые в отчёте стоят одной строкой: иначе расстановка
# рати занимает семь строк и топит остальную летопись.
_DEPLOY_PAIRS = [
    (("левое крыло", "Левое крыло"), ("правое крыло", "Правое крыло")),
    (("центр", "Центр"), ("второй эшелон", "Второй эшелон")),
    (("тыл", "Тыл"), ("глубокий тыл", "Обоз")),
]


def _sector_text(section: dict | None) -> str:
    return ", ".join(f"{ru_name(c).capitalize()} ×{n}"
                     for c, n in (section or {}).items() if n > 0)


def _deployment_blocks(deployment: dict | None) -> list[str]:
    """Строи — коротко, по строке на группу секторов: авангард, крылья/центр и тыл."""
    deployment = deployment or {}
    blocks = []
    avant = _sector_text(deployment.get("передовая ударная линия"))
    if avant:
        blocks.append(f"Авангард: {avant}")
    for (key1, lbl1), (key2, lbl2) in _DEPLOY_PAIRS:
        parts = []
        left = _sector_text(deployment.get(key1))
        right = _sector_text(deployment.get(key2))
        if left:
            parts.append(f"{lbl1}: {left}")
        if right:
            parts.append(f"{lbl2}: {right}")
        if parts:
            blocks.append(" · ".join(parts))
    return blocks


# Погода и место боя. На исход они не влияют — это картина, а не правило,
# поэтому живут в зачине, а не рядом с настоящими модификаторами: под заголовком
# «Ратное поле» игрок искал в пейзаже механику, которой там нет. Но выдумкой они
# больше не являются: погода берётся из текущего сезона (`game/season.py`), а
# место — из самой клетки боя (`game/worldmap.py`: рельеф клетки и биом по
# широте). Раньше оба списка были общими и выбирались жребием: в июле могло
# мести, а «бой у кромки леса» шёл среди ровного поля.
SEASON_WEATHER = {
    "winter": [
        "Снежная крупа секёт лица, ветер рвёт знамёна.",
        "Мороз крепчает: дыхание белым паром, земля звенит под копытами.",
        "Низкое серое небо, снег визжит под сапогами.",
    ],
    "spring": [
        "Утренник сменился оттепелью: земля раскисла, ноги вязнут.",
        "Тёплый дождь моросит — доспехи тяжелеют от сырости.",
        "Весенний ветер несёт запах оттаявшей земли.",
    ],
    "summer": [
        "Знойный полдень; пыль стоит столбом над полем брани.",
        "Душно перед грозой — вдалеке ворчит гром.",
        "Ясный день; блеск доспехов слепит глаза с обеих сторон.",
    ],
    "autumn": [
        "Сырой туман стелется по земле, скрывая движения ратей.",
        "Холодный дождь сечёт — знамёна отяжелели от воды.",
        "Резкий ветер гонит по полю палую листву.",
    ],
}

# У края света своя непогода, и бывает она только в свой сезон: пурга в июле
# или суховей в январе — это уже не погода, а выдумка.
BIOME_WEATHER = {
    ("snow", "winter"): "Пурга метёт по тундре — в двух шагах ничего не видать.",
    ("snow", "autumn"): "С полуночи тянет стылой крупой, земля уже схватилась льдом.",
    ("desert", "summer"): "Суховей идёт по степи, неся горячую пыль.",
    ("desert", "spring"): "С полудня тянет сухим ветром — трава шуршит под ногами.",
}

# Рельеф клетки боя — из карты, а не из общего списка.
TERRAIN_LINES = {
    "🟩": "Поле ровное и открытое — до окоёма ни куста.",
    "🌲": "Поле стиснуто лесом — с флангов подступает чаща.",
    "🌾": "Поле перерезано балками, ковыль стоит по пояс.",
    "⛰": "Бой идёт на взгорье — окрест видно далеко.",
    "💧": "Поле у самой воды: в низине топь и осока.",
}
# Открытая ровность на краю света — не «ровное поле», а тундра или степь.
BIOME_PLAIN_LINES = {
    "snow": "Кругом тундра: стылая земля в пятнах снега, ветер с полуночи.",
    "desert": "Степь до самого горизонта — только ковыль под ветром.",
}

# Погода держится не на весь сезон, а на свой день и свой край: рати в одной
# округе в один день видят одно небо, а назавтра и в соседней округе — другое.
# Поэтому бой не переписывается по-новому при каждом открытии отчёта.
WEATHER_REGION = 20


def _hero_skill_lines(flags) -> list[str]:
    """Витяжьи механики, что были в бою, — словами понятными игроку."""
    from game.heroes import mechanic_rules
    return mechanic_rules(flags)


def _wall_line(report: dict) -> str | None:
    """Что стало со стеной — одна строка одна на всю игру.

    Её читают и «Условия боя» в разборе, и карточка боя: раньше это был процент
    к силе обороны (число без смысла и без способа на него повлиять), теперь —
    прочность, пролом и был ли осадный обоз. Без обоза пролома не будет: это и
    есть ответ на «почему не вышло».
    """
    wall = report.get("wall") or {}
    if not wall:
        return None
    from game.ram import ram_battle_note
    from game.wall import wall_title
    title = wall_title(wall.get("level", 0))
    ram = ram_battle_note(wall.get("ram"))
    if wall.get("breached"):
        # Имя тому, кто пробил: без тарана стену прогрызли топорами.
        who = "тараном " if (wall.get("ram") or {}).get("used") else ""
        return "🏰 {} проломлена {}на {}-м ходу — бой пошёл за стеной.".format(
            title, who, wall.get("breach_round"))
    hp, left = wall.get("hp", 0), wall.get("hp_left", 0)
    # Пункты короткие нарочно: строку о стене вычитывает audit (лимит 110 знаков),
    # а всё вместе должно читаться одним взглядом. «Стена ур. 5 …» уже сказано
    # в заголовке, поэтому лишний раз повторять его словами не надо.
    parts = ["пролом не сделан (прочность {:.0f} из {:.0f})".format(left, hp)
             if left < hp else "встретила приступ целой"]
    if not wall.get("train"):
        parts.append("обоза в походе не было")
    else:
        # Обозу нужна прислуга — обозники. Без них орудиям и тарану работать
        # некому, а с ними пролом идёт скорее (см. balance.SIEGE_CREW_*).
        crew = int(wall.get("crew", 0) or 0)
        share = float(wall.get("crew_share", 0.0) or 0.0)
        if crew <= 0:
            parts.append("обоз без прислуги")
        elif share < 0.999:
            parts.append("обозу не хватало обозников")
        else:
            parts.append("обоз в полную силу")
    if ram:
        parts.append(ram)
    return "🏰 {}: {}.".format(title, " · ".join(parts))


def _conditions_lines(report: dict, attacker: bool) -> list[str]:
    """Условия именно ЭТОГО боя: то, что действительно решало исход.

    Раньше здесь стояло «Ратное поле»: случайная погода, случайная местность,
    таблица «род против рода» (её игрок знает и без отчёта) и «перевес в сборке»
    — проценты без понятного смысла. Теперь блок собирается только из настоящих
    модификаторов боя: стена, жрецы, витяжьи механики. Нет ни одного — нет и
    заголовка.
    """
    lines = []
    # Стена говорит о себе сама: сколько у неё было прочности, сколько осталось
    # и был ли пролом. Раньше здесь стоял процент к силе обороны — число без
    # понятного игроку смысла и без единого способа на него повлиять.
    wall_text = _wall_line(report)
    if wall_text:
        lines.append("  " + wall_text)
    mine_c = report.get("caster_a" if attacker else "caster_d", 0) or 0
    foe_c = report.get("caster_d" if attacker else "caster_a", 0) or 0
    if mine_c or foe_c:
        parts = []
        if mine_c:
            parts.append("нашу на +{}%".format(mine_c))
        if foe_c:
            parts.append("вражескую на +{}%".format(foe_c))
        lines.append("  🕯 Жрецы усилили рати: " + ", ".join(parts) + ".")
    mine = _hero_skill_lines(report.get("hero_flags_a" if attacker else "hero_flags_d"))
    foe = _hero_skill_lines(report.get("hero_flags_d" if attacker else "hero_flags_a"))
    if mine:
        lines.append("  🎯 Наши витязи: " + _rules_line(mine) + ".")
    if foe:
        lines.append("  🎯 Витязи врага: " + _rules_line(foe) + ".")
    return (["⚙ Условия боя:"] + lines) if lines else []


# Слова о залпах по фазам боя: игроку — где стреляли, а не как эта фаза
# называется в движке.
_SHOT_PHASE_WORDS = {"дистанция": "на дистанции", "сближение": "на сближении",
                     "свалка": "в свалке"}


def _kills_sum(kills: dict) -> int:
    return sum(max(0, int(v or 0)) for v in (kills or {}).values())


def _first_turn(turns: list, key: str, value=True) -> int:
    """Первый ход, когда в отчёте выполнилось условие (0 — не случалось)."""
    for row in turns:
        if row.get(key) == value:
            return int(row.get("turn") or 0)
    return 0


# С какой доли потерь залпы попадают в «причину». Ниже половины это шум свалки,
# и называть стрелков значило бы отдавать им чужую работу.
SHOT_CAUSE_SHARE = 0.5


def _shot_cause(report: dict, attacker: bool) -> str | None:
    """Чьи залпы снесли больше половины потерь проигравшего.

    Карточка называла перевес и ход перелома, но молчала о том, отчего строй
    поредел ещё до свалки: игрок видел счёт потерь и не знал, что большую
    часть сняли стрелы. Числа берём из журнала боя — убитые залпом уже входят
    в потери движка (`engine_losses`), — но называем только долю словами:
    пара чисел здесь только мешает, точные числа стоят в «Разборе боя».
    """
    # Читатель и его противник — а не стороны «атакующий/защитник»: одна и та же
    # сеча рассказывается с двух колоколен, и «наши» у них разные.
    my_side, foe_side = ("a", "d") if attacker else ("d", "a")
    mine_won = bool(report.get("won")) if attacker else not report.get("won")
    # Потери проигравшего и залпы того, кто их нанёс: победитель всегда тот,
    # кто стрелял по отступающим.
    shooter, victim = (foe_side, my_side) if mine_won else (my_side, foe_side)
    shots = _kills_sum(report.get("ranged_" + shooter) or {})
    lost = sum((report.get("losses_" + victim) or {}).values())
    # Убитые залпом — часть этих же потерь; счёт выше потерь мог бы выйти
    # только из округления, и такому доводу верить нельзя.
    if not lost or not shots or shots > lost or shots < lost * SHOT_CAUSE_SHARE:
        return None
    return ("наши залпы снесли свыше половины их потерь" if mine_won
            else "их залпы снесли свыше половины наших потерь")


def _shots_lines(report: dict, attacker: bool) -> list[str]:
    """Работа стрелков и птиц — числами, без процентов и множителей.

    Раньше всё стояло одной строкой в сто девяносто знаков: «наши стрелки сняли
    297 воинов, их — 253 воина, наши птицы выбили 50 чужих стрелков, их
    птицы — 35 наших (на дистанции 69 против 22, на сближении …)». В переписке
    такая строка переносится сама, и с телефона её читают как кашу. Теперь
    у залпов свой заголовок и по строке на дело — как у потерь и добычи.
    """
    mine = report.get("ranged_a" if attacker else "ranged_d") or {}
    foe = report.get("ranged_d" if attacker else "ranged_a") or {}
    birds_m = _kills_sum(report.get("hunt_a" if attacker else "hunt_d") or {})
    birds_f = _kills_sum(report.get("hunt_d" if attacker else "hunt_a") or {})
    mine_n, foe_n = _kills_sum(mine), _kills_sum(foe)
    items = []
    # Падеж после числа: «сняли 53 воина», а не «53 воинов», и «15 стрелков»,
    # а не «15 стрелка». Формы считает тот же `plural`, что и в остальных текстах.
    if mine_n and foe_n:
        items.append("наши стрелки сняли {} {}, их — {} {}".format(
            mine_n, _ru_plural(mine_n, "воина", "воина", "воинов"),
            foe_n, _ru_plural(foe_n, "воина", "воина", "воинов")))
    elif mine_n or foe_n:
        n = mine_n or foe_n
        items.append("{} стрелки сняли {} {}".format(
            "наши" if mine_n else "их", n, _ru_plural(n, "воина", "воина", "воинов")))
    if birds_m and birds_f:
        items.append("наши птицы выбили {} чужих {}, их птицы — {} наших".format(
            birds_m, _ru_plural(birds_m, "стрелка", "стрелка", "стрелков"), birds_f))
    elif birds_m:
        items.append("наши птицы выбили {} чужих {}".format(
            birds_m, _ru_plural(birds_m, "стрелка", "стрелка", "стрелков")))
    elif birds_f:
        items.append("их птицы выбили {} наших {}".format(
            birds_f, _ru_plural(birds_f, "стрелка", "стрелка", "стрелков")))
    # Где стреляли — только там, где стреляли обе стороны: «на дистанции 40»
    # без второго числа — не сравнение, а пустая строка. Обычно три фазы влезают
    # в один пункт; когда рати огромны, числа длинные и пункт разбивается.
    phases = []
    for bucket in ("дистанция", "сближение", "свалка"):
        m, f = int(mine.get(bucket) or 0), int(foe.get(bucket) or 0)
        if m and f:
            phases.append("{} {} против {}".format(_SHOT_PHASE_WORDS[bucket], m, f))
    if len(phases) >= 2:
        joined = ", ".join(phases)
        items.extend([joined] if len(joined) <= 104 else phases)
    return items


def _fight_line(report: dict, attacker: bool) -> str:
    """Свалка: когда чей строй просел — по ходам, а не «в какой-то момент».

    Тыл здесь не называем: в движке он открывается от собственного конного
    перевеса (`_flank_status`), и строка «наш тыл открыт» в победном бою
    читается как ошибка, а не как факт. Строй же говорит ровно то, что было.
    """
    turns = report.get("turns") or []
    mine_key = "formation_state_a" if attacker else "formation_state_d"
    foe_key = "formation_state_d" if attacker else "formation_state_a"
    thin_foe = _first_turn(turns, foe_key, "разрежен")
    broken_foe = _first_turn(turns, foe_key, "прорван")
    thin_mine = _first_turn(turns, mine_key, "разрежен")
    broken_mine = _first_turn(turns, mine_key, "прорван")
    parts = []
    if thin_foe and broken_foe and broken_foe != thin_foe:
        parts.append("их строй разрежен на {}-м ходу и прорван на {}-м".format(
            thin_foe, broken_foe))
    elif broken_foe:
        parts.append("их строй прорван на {}-м ходу".format(broken_foe))
    elif thin_foe:
        parts.append("их строй к концу разрежен")
    if thin_mine and broken_mine and broken_mine != thin_mine:
        parts.append("наш строй разрежен на {}-м и прорван на {}-м".format(
            thin_mine, broken_mine))
    elif broken_mine:
        parts.append("наш строй прорван на {}-м ходу".format(broken_mine))
    elif thin_mine:
        parts.append("наш строй к концу разрежен")
    if not parts:
        parts.append("к концу боя оба строя стояли")
    return " · ".join(parts)


def _pursuit_line(report: dict, attacker: bool) -> str:
    """Погоня: гнали ли бегущих и чья конница это делала."""
    if not report.get("pursuit"):
        return "погони не было"
    won_mine = bool(report.get("won")) if attacker else not report.get("won")
    return "наша конница гнала бегущих" if won_mine else "их конница гнала наших"


def _phases_lines(report: dict, attacker: bool) -> list[str]:
    """Как шёл бой — три такта: залпы, свалка, погоня.

    Карточка боя говорит, чем кончилось, и стоит сразу после сечи. Здесь —
    из чего это вышло: кто кого проредил на дистанции, на каком ходу дрогнул
    чужой строй и открылся тыл, гнали ли бегущих. Все числа — из журнала ходов
    движка (`game.battle`), а не из пересказа: одно событие — одна строка,
    а у залпов их несколько — потому и столбик.
    """
    if not report.get("turns"):
        return []
    lines = []
    shots = _shots_lines(report, attacker)
    if shots:
        lines.append("  🏹 Залпы:")
        lines += ["    • " + item for item in shots]
    lines.append("  🛡 Свалка: " + _fight_line(report, attacker) + ".")
    lines.append("  🐎 Погоня: " + _pursuit_line(report, attacker) + ".")
    return ["⚔ Как шёл бой:"] + lines


def _rules_line(rules: list) -> str:
    """Механики витязей одной строкой — только названия, без объяснений.

    Больше двух не перечисляем: иначе строка уезжает за сотню знаков и её
    перестают читать.
    """
    if len(rules) <= 2:
        return ", ".join(rules)
    return ", ".join(rules[:2]) + " и другие"


def _list_lines(head: str, items: list) -> list[str]:
    """Перечень под заголовком — по пункту на строку.

    Потерь и добычи после боя набирается на восемь-девять родов, и в строку они
    уезжали далеко вправо: «пехота −271, стрелки −178, ловчие птицы −171,
    целители −48» в мессенджере переносится сам, и с телефона это читается
    кашей. Теперь у перечня один заголовок и столбик пунктов — как у всех
    прочих перечислений в игре.
    """
    if not items:
        return []
    return headed(head.strip(), items).splitlines()


def _loot_lines(head: str, items: list, note: str = "") -> list[str]:
    """Добыча: заголовок и по ресурсу на строку.

    Оговорка «сдаст по возвращении рати» раньше приписывалась к последнему
    ресурсу и читалась так, будто сказана про железо. Теперь она стоит в самом
    заголовке, а ресурсы идут столбиком.
    """
    head = (head.strip().rstrip(": ") or "📦 Добыча")
    if note:
        head = "{} ({})".format(head, note)
    return _list_lines(head + ":", items)


def losses_total(net: dict | None, saved: dict | None) -> int:
    """Сколько воинов выбыло из строя до лечения: безвозвратные и выхоженные.

    Один счёт на карточку боя и на весть о штурме Архикургана: оба места
    называют одно число, и разойтись им нечем.
    """
    return sum((net or {}).values()) + sum((saved or {}).values())


def _loss_lines(net: dict | None, saved: dict | None) -> list[str]:
    """Потери: сколько выбыло до лечения, кто не вернётся и кого выходили.

    `net` — это уже ЧИСТЫЙ итог (за вычетом выхоженных), `saved` — кого
    вернули лекари. Общее число выбывших стоит один раз, суммой обоих: без
    него род, выхоженный целиком, появлялся только в строке лекарей, и
    выходило, будто целители воскрешают птиц без всяких потерь. Список
    безвозвратных и список выхоженных идут по-прежнему: роды — по величине
    потерь, самое дорогое видно первым. Когда лекарей в рати нет и выхаживать
    некого, общего числа нет: оно повторило бы сумму строки «Потери».
    """
    net = {c: n for c, n in (net or {}).items() if n}
    saved = {c: n for c, n in (saved or {}).items() if n}
    if not net and not saved:
        return []
    lines = []
    if saved:
        lines.append("⚔ Выбыло из строя: {}".format(losses_total(net, saved)))
    if net:
        order = sorted(net.items(), key=lambda item: (-item[1], ru_name(item[0])))
        lines += _list_lines("⚔ Потери: ",
                             ["{} −{}".format(ru_name(c), n) for c, n in order])
    if saved:
        lines += _list_lines("💚 Лекари вернули в строй: ",
                             ["{} +{}".format(ru_name(c), n) for c, n in saved.items()])
    return lines


def _enemy_loss_lines(report: dict, attacker: bool) -> list[str]:
    """Потери неприятеля — тем же счётом, что и свои.

    О чужом убытке отчёт до этого молчал: игрок видел свою цену боя и полосу
    враждебного строя, а сколько враг потерял на самом деле — считал сам.
    Числа те же, что и в «Потерях»: безвозвратные, за вычетом выхоженных
    чужими лекарями.
    """
    foe = {c: n for c, n in (report.get("losses_d" if attacker else "losses_a")
                             or {}).items() if n}
    if not foe:
        return []
    order = sorted(foe.items(), key=lambda item: (-item[1], ru_name(item[0])))
    return _list_lines("⚔ Потери врага: ",
                       ["{} −{}".format(ru_name(c), n) for c, n in order])


def _ratio_num(value: float) -> str:
    if value >= 10:
        return "{:.0f}".format(value)
    return ("{:.1f}".format(value)).rstrip("0").rstrip(".")


# С какого перевеса число перестаёт что-то значить: «×2489» — это уже не ответ
# на «почему», а сбой вывода, и внимание оно забирает, ничего не сказав.
RATIO_WORD_FROM = 100


def _ratio_word(ratio: float) -> str:
    """Перевес словами: «×2.4» — точное число, а с сотни уже «многократный»."""
    if ratio >= RATIO_WORD_FROM:
        return "многократный"
    return "×{}".format(_ratio_num(ratio))


def _plan_line(report: dict, attacker: bool) -> str | None:
    """Замысел боя одной строкой: он и правда был, и его выбрал игрок.

    Замысел видят обе стороны: атакующему он напоминает, с чем рать вышла,
    защитнику — что против него задумали. Объяснений и цифр нет: чем это
    обернулось, рассказали бой и числа потерь.
    """
    from game.plans import title
    name = title(report.get("plan"))
    if not name:
        return None
    return "⚔ Замысел боя: {}.".format(name.lower()) if attacker \
        else "⚔ Замысел врага: {}.".format(name.lower())


def _forces_line(report: dict, attacker: bool) -> str:
    """Силы сторон одной строкой: только числа, без приговора.

    Перевес словами стоит в «причине» — там он и читается как причина исхода.
    В двух соседних строках один и тот же «перевес ×1.1» игрок читал как
    повтор.

    Подписи «Наши силы:» и «Наша рать:» сохранены: игрок узнаёт знакомую
    строку, и это же ждут проверки старых тестов. У города у стороны есть
    оборона (стены и посад), в поле — только рать: там «оборона врага»
    звучала бы про стену, которой в чистом поле нет.
    """
    field = bool(report.get("field"))
    if _is_undefended(report):
        # Город без защитников: ноль в строке сил читается как ошибка счёта, а
        # «нет защитников» — это и есть сила обороны. Своя сторона тут только у
        # штурмующего: у защитника и рати-то нет, и чужая мощь не его.
        if attacker:
            return "Наши силы: {} · защитников нет".format(ceil(report["power_a"]))
        return "Наша оборона: нет защитников · враг: {}".format(ceil(report["power_a"]))
    if attacker:
        if report.get("objective") == "arch":
            foe_label = "орда"
        else:
            foe_label = "рать врага" if field else "оборона врага"
        return "Наши силы: {} · {}: {}".format(
            ceil(report["power_a"]), foe_label, ceil(report["power_d"]))
    # Подписи сторон — одним языком с обеих колоколен: «Наша рать · рать врага»
    # в поле и «Наша оборона · враг» у города. Без этого защитник в поле читал
    # «Наша рать: 213 · враг: 18027» — рать против «врага» вообще.
    mine_label = "Наша рать" if field else "Наша оборона"
    foe_label = "рать врага" if field else "враг"
    return "{}: {} · {}: {}".format(
        mine_label, ceil(report["power_d"]), foe_label, ceil(report["power_a"]))


def _pursuit_clause(report: dict, attacker: bool) -> str | None:
    """Погоня — хвост итоговой строки, а не отдельное известие.

    Раньше погоня стояла своей строкой после итога: выходило четыре концовки
    подряд. Теперь это одна фраза о том, чем бой кончился для бегущих.
    """
    if not report.get("pursuit"):
        return None
    # Гонит всегда победитель — значит, для победившего это «наша» конница,
    # а для бежавшего «вражеская», с какой бы стороны он ни был.
    mine_won = report["won"] if attacker else not report["won"]
    if not mine_won:
        return "вражеская конница бросилась в погоню"
    if not attacker:
        return "наша конница бросилась в погоню"
    # Взяли город: гнать бегущих можно только до ворот — в самом городе конного
    # боя уже нет. Смотрим на поле боя, а не на название похода: лагерь ватаги
    # бьётся тем же «attack», но стоит в чистом поле, и городских ворот там нет.
    if (not report.get("field")
            and report.get("objective") in ("attack", "rob", "slaves")):
        return "наша конница гнала бегущих до самых городских ворот"
    return "наша конница продолжила преследование отступающих"


def _survival_line(total: int, losses: dict, tail: str | None = None,
                   counts: bool = True) -> str:
    """Итог: сколько рати уцелело (в процентах и в штуках) и что было после.

    `counts=False` — когда числа уцелевших уже стоят выше: в карточке это
    строка «⚔ Рать», и второе «из M воинов» было бы тем самым вторым счётом
    об одной рати, от которого мы уходим. Без чисел остаётся процент и то,
    что было после боя.
    """
    left = max(0, total - sum(losses.values()))
    pct = round(left * 100 / total) if total else 0
    if counts:
        # «из 1 воина», «из 2 воинов»: после «из» нужен родительный падеж.
        unit = _ru_plural(total, "воина", "воинов", "воинов")
        line = "⚔ Итог: рать уцелела на {}% ({} из {} {})".format(
            pct, left, total, unit)
    else:
        line = "⚔ Итог: рать уцелела на {}%".format(pct)
    return line + " — " + tail + "." if tail else line


def _ru_plural(count: int, one: str, few: str, many: str) -> str:
    """Русское согласование числительного: 1 враг · 2 врага · 5 врагов."""
    return plural(count, one, few, many)


def _deployment_lines(report: dict, attacker: bool) -> list[str]:
    """Распорядок ратей: кто и в каком строю вышел на эту сечу.

    Всё остальное о бое игрок уже прочитал в карточке (исход, причина,
    силы, строй, потери, добыча) — повторять её в разборе ни к чему.
    """
    state = report.get("battle_state", {})
    own_key = "deployment_a" if attacker else "deployment_d"
    foe_key = "deployment_d" if attacker else "deployment_a"
    own_fallback = "formation_a" if attacker else "formation_d"
    foe_fallback = "formation_d" if attacker else "formation_a"
    own_blocks = _deployment_blocks(state.get(own_key))
    foe_blocks = _deployment_blocks(state.get(foe_key))
    lines = []
    if own_blocks:
        lines.append("🧭 Расстановка рати:")
        lines += ["  " + b for b in own_blocks]
    else:
        lines.append("🧭 Расстановка рати: " + report.get(own_fallback, "нет войск"))
    if foe_blocks:
        lines.append("🧭 Расстановка противника:")
        lines += ["  " + b for b in foe_blocks]
    else:
        lines.append("🧭 Расстановка противника: " + report.get(foe_fallback, "нет войск"))
    return lines


# Как называется полевая сеча в отчёте: перехват, встречный бой, лагерь ватаги.
# Города в ней нет, поэтому и вердикт — про поле, а не про городище.
_FIELD_HEADS = {
    "meet": "Встречный бой",
    "intercept": "Перехват",
    "camp": "Лагерь ватаги",
    "raid": "Налёт в поле",
    "rob": "Грабёж",
}


def _field_head(report: dict) -> str:
    return _FIELD_HEADS.get(report.get("objective"), "Бой в поле")


def _field_verdict(report: dict, attacker: bool) -> str:
    """Вердикт полевого боя: ни города, ни стен — только кто удержал поле.

    Раньше обе стороны читали городские формулировки («Защита городища
    «X» пала»), хотя бой шёл в поле: у рати в чистом поле нет ни вала, ни
    посадского двора, который можно потерять или удержать.
    """
    head = _field_head(report)
    # Где сошлись — в самой строке: карточка боя коротка, и координат в ней
    # больше нет нигде, а без них игрок не найдёт ни место боя, ни свою рать.
    place = report.get("place")
    if place:
        head = "{} у ({},{})".format(head, place[0], place[1])
    won = report["won"]
    if attacker:
        return ("⚔ {}: поле осталось за нами.".format(head)
                if won else
                "⚔ {}: поле осталось за неприятелем.".format(head))
    return ("⚔ {}: мы не удержали поле.".format(head) if won else
            "🛡 {}: мы удержали поле.".format(head))


def _weather_line(place, season: str | None = None, day: int | None = None) -> str:
    """Погода боя — из сезона, а формулировка — из дня и края.

    Сезон берётся из `game/season.py`, край — из биома широты клетки. Сама
    формулировка выбирается по (день, округа, биом): она одинакова для одной
    округи в один день и меняется на другой день — то есть держится как
    настоящая погода, а не подбрасывается заново при каждом отчёте.
    """
    from game import worldmap
    if season is None:
        from game.season import current_season_key
        season = current_season_key()
    if day is None:
        from datetime import date
        day = date.today().timetuple().tm_yday
    x = y = None
    if place:
        x, y = int(place[0]), int(place[1])
    biome = worldmap.biome_at_y(y) if y is not None else None
    # Особый случай края света (пурга в тундре зимой) важнее общего списка сезона.
    special = BIOME_WEATHER.get((biome, season))
    if special:
        return special
    lines = SEASON_WEATHER.get(season) or SEASON_WEATHER["summer"]
    if x is None or y is None:
        return lines[0]
    seed = "{}|{}|{}|{}|{}".format(day, x // WEATHER_REGION, y // WEATHER_REGION,
                                   biome, season)
    return random.Random(seed).choice(lines)


def _terrain_line(place) -> str:
    """Место боя — по клетке: рельеф берём с карты, биом — по широте."""
    from game import worldmap
    if not place:
        # Без места (старый отчёт, тестовый бой) — нейтральное ровное поле.
        return TERRAIN_LINES["🟩"]
    x, y = int(place[0]), int(place[1])
    base = worldmap.terrain_base(worldmap.terrain_at(x, y))
    if base == "🟩":
        plain = BIOME_PLAIN_LINES.get(worldmap.biome_at_y(y))
        if plain:
            return plain
    return TERRAIN_LINES.get(base, TERRAIN_LINES["🟩"])


def _decided_turn(report: dict, attacker: bool):
    """Где сломалась проигравшая сторона: (номер хода, это мы, отчего).

    Нужно для строки «почему»: «перевес ×2.8 и наш строй иссяк на 5-м ходу»
    объясняет игроку куда больше, чем один итог «уцелело 38%». Ход, на котором
    рать вышла из боя, движок записал сам — по нему бой и кончился; отчего она
    это сделала («иссяк», «без строя», «приступ») он тоже помнит, поэтому
    причину читаем из отчёта, а не догадываемся по строкам ходов.
    """
    my_won = report.get("won") if attacker else not report.get("won")
    if my_won:
        side, mine = ("d" if attacker else "a"), False
    else:
        side, mine = ("a" if attacker else "d"), True
    turn = report.get("retreat_round")
    if not turn:
        return None
    return turn, mine, report.get("retreat_why_" + side) or "иссяк"


def _wrap_parts(head: str, parts: list, width: int = 100) -> list:
    """Строка из частей, разложенная по строкам так, чтобы её читали.

    «Причина» собирается из фактов и легко перерастает сотню знаков — такие
    строки игрок не читает вовсе. Перенос идёт по разделителю « · », а
    продолжения — с отступом, как в перечнях потерь.
    """
    out, cur = [], None
    for part in parts:
        if cur is None:
            cur = head + part
        elif len(cur) + 3 + len(part) > width:
            out.append(cur)
            cur = "  " + part
        else:
            cur += " · " + part
    if cur:
        out.append(cur)
    return out


def _verdict_reason(report: dict, attacker: bool) -> list:
    """Почему бой кончился именно так — одними фактами, без догадок.

    Игрок ищет ответ сразу после вердикта, а раньше его не было вовсе:
    приходилось самому сопоставлять «условия боя», силы и итог. Числа берём
    ровно те, что решали: перевес в силах, работу залпов по чужому строю и
    ход, на котором дрогнула проигравшая сторона. О стене здесь молчим: её
    прочность, пролом и осадный обоз стоят в «условиях боя», а один факт —
    одно место в отчёте.
    """
    parts = []
    # Порядок — по важности: сперва перевес в силах, потом перелом.
    mine = report.get("power_a" if attacker else "power_d") or 0
    foe = report.get("power_d" if attacker else "power_a") or 0
    if mine and foe:
        if mine > foe * 1.05:
            parts.append("наш перевес {}".format(_ratio_word(mine / foe)))
        elif foe > mine * 1.05:
            parts.append("перевес врага {}".format(_ratio_word(foe / mine)))
        else:
            parts.append("силы почти равны")
    # Чем проредили до свалки: без этой строки игрок видел только счёт потерь
    # и не знал, что большую часть из них сняли стрелы.
    shot_cause = _shot_cause(report, attacker)
    if shot_cause:
        parts.append(shot_cause)
    if report.get("decided_by_score"):
        # Бой решил не перелом, а счёт: никто не сломил соперника (обе рати
        # дрогнули или ни одна не дрогнула до конца ходов), и поле осталось
        # за тем, кто сохранил больше своего строя. Про перелом молчим: он
        # исход не решал, а ход, где рать вышла из боя, и так виден в картине
        # сечи.
        mine_kept = float(report.get("keep_a" if attacker else "keep_d") or 0)
        foe_kept = float(report.get("keep_d" if attacker else "keep_a") or 0)
        live_a, live_d = _live_counts(report)
        mine_live = live_a if attacker else live_d
        foe_live = live_d if attacker else live_a
        if not mine_live or not foe_live:
            # Рать истреблена — тут решала не воля и не счёт: говорить «никто не
            # сломил соперника» над выбитой ратью значило бы читать своё же
            # правило ей в лицо. Счёт сохранённого строя тоже ни о чём: у одной
            # стороны этого строя нет вовсе.
            # Речь именно о строе: обоз и тыл в схватке не были и могут уцелеть
            # — «рать истреблена» о них было бы неправдой.
            parts.append("в нашем строю не осталось никого" if not mine_live
                         else "в строю неприятеля не осталось никого")
        else:
            parts.append("никто не сломил соперника")
        if mine_live and foe_live:
            if mine_kept == foe_kept:
                # Счёт равный — назвать «лучше» чью-то рать нельзя, у обеих
                # уцелел тот же строй. И про жребий молчим: исход должен
                # читаться как решение боя, а не как бросок монетки. Говорим
                # только то, что видно с поля: последнее слово осталось за
                # той ратью, что и удержала поле.
                mine_won = report.get("won") if attacker else not report.get("won")
                parts.append("строй уцелел поровну, последнее слово осталось за {}"
                             .format("нашей ратью" if mine_won else "ратью неприятеля"))
            else:
                parts.append("счётом потерь: наш строй сохранён {}".format(
                    "лучше" if mine_kept > foe_kept else "хуже"))
    decided = None if report.get("decided_by_score") else _decided_turn(report, attacker)
    if decided:
        turn, mine_broke, how = decided
        ranks = "наш строй" if mine_broke else "строй неприятеля"
        front = "наш передний строй" if mine_broke else "передний строй неприятеля"
        if how == "приступ":
            # Приступ захлебнулся у целой стены: рать ушла сама, без разгрома.
            parts.append("приступ захлебнулся на {}-м ходу".format(turn))
        elif how == "без строя":
            parts.append("{} смяли на {}-м ходу".format(front, turn))
        elif how == "перелом":
            # Рать видела, что её строй тает быстрее чужого, и отошла целой:
            # числа обеих ратей стоят на карточке строкой «⚔ Рать», так что
            # причина говорит о переломе, а не повторяет счёт уцелевших.
            parts.append("на {}-м ходу {} редел быстрее {}".format(
                turn, "наш строй" if mine_broke else "строй неприятеля",
                "вражеского" if mine_broke else "нашего"))
        else:
            # Иссяк именно строй: обоз и тыл стоят в тылу и могут уцелеть,
            # а бой ведут боевые рода.
            parts.append("{} иссяк на {}-м ходу".format(ranks, turn))
    elif (not report.get("decided_by_score") and not report.get("field")
            and report.get("objective") != "arch"):
        # Бой за город, на котором никто не ушёл: город берут проломом или
        # перевесом живого строя. Без
        # этого довода причина молчала бы вовсе, и игрок читал бы один перевес
        # там, где рать стояла до конца ходов, а бой всё равно кончился.
        # О механике не рассказываем: только факт — чьего строя больше осталось.
        live_a, live_d = _live_counts(report)
        if report["won"]:
            parts.append("воинов в строю у нас осталось больше"
                         if attacker else "воинов в строю у защитников не хватило")
        elif live_a <= live_d:
            parts.append("воинов в строю у нас не хватило"
                         if attacker else "воинов в строю у защитников хватило")
        # А если нашего строя осталось больше, а город всё равно удержался —
        # решила не численность: город удержала целая стена, и о ней сказано
        # строкой стены. Повторять её в причине незачем.
    return _wrap_parts("Причина: ", parts) if parts else []


# Художественные строки взятия города без боя (сторожа разбежалась, защит нет).
_TAKE_NO_BATTLE_A = [
    "Городище «{}» не выставило защитников. Рать вошла без боя.",
    "Створы «{}» распахнулись.",
    "Пустые стены «{}» молчали. Рать вступила на вал.",
]


def _battle_verdict(report: dict, attacker: bool, city_name: str, owner: str) -> str:
    """Первая строка боя — одна на карточку и на разбор.

    Собирается в одном месте, чтобы карточка и «Разбор боя» говорили одним
    голосом: расходилось ровно это место, когда вердикт правили в одном из них.
    """
    if report.get("objective") == "arch":
        # Орда Архикургана — не город и не поле: её либо рассеяли, либо нет.
        return ("⚔ Архикурган взят. Орда рассеяна по степям!" if report["won"]
                else "💔 Архикурган устоял: рать отступила с потерями.")
    if _is_undefended(report):
        script = _TAKE_NO_BATTLE_A if attacker else _TAKE_NO_BATTLE_D
        return _pick_seq(*[s.format(city_name) for s in script])
    if report.get("field"):
        return _field_verdict(report, attacker)
    if attacker:
        return ("⚔ Городище «{}» ({}) взято приступом!".format(city_name, owner)
                if report["won"] else
                "🛡 Поход на «{}» завершился неудачей.".format(city_name))
    return ("🛡 Защита городища «{}» пала.".format(city_name) if report["won"]
            else "🛡 Защита городища «{}» устояла.".format(city_name))


# Ступени строя: сколько клеток осталось → цвет. Цвет идёт по тому же счёту,
# что виден в самих клетках: четыре-пять стоят — строй держится (зелёный),
# три — переломлен (жёлтый), две — на исходе (оранжевый), одна и меньше —
# почти никого (красный). Полоса из «██░░» говорила только длину: цвет
# и длину видно вместе, и стороны в строке сравниваются одним взглядом.
_SQUARE_STEPS = ((4, "🟩"), (3, "🟨"), (2, "🟧"), (0, "🟥"))


def _squares(share: float, cells: int = 5) -> str:
    """Доля целого цветными квадратами: десять клеток заменены пятью цветными.

    Пустая клетка — убыль; цвет говорит, чем эта убыль обошлась рати.
    """
    share = max(0.0, min(1.0, float(share or 0.0)))
    filled = int(round(share * cells))
    colour = _SQUARE_STEPS[-1][1]
    for border, cell in _SQUARE_STEPS:
        if filled >= border:
            colour = cell
            break
    return colour * filled + "⬜" * (cells - filled)


def _live_counts(report: dict) -> tuple[int, int]:
    """Сколько живого строя осталось у атакующего и у защитника.

    Строй — боевые рода: обоз, лекари и жрецы в схватку не входят и здесь не
    считаются. Начало боя берётся из отчёта, конец — с последнего хода; у боя
    без ходов обе стороны при своих.

    Особый случай — страховка: в бою, где не погиб никто, потери назначаются
    после сечи, и счёт последнего хода о них не знает. Брать его там значило бы
    показывать целый строй рядом с «Итог»ом, который уже назвал раскатку.
    """
    start_a = report.get("combat_a_total") or 0
    start_d = report.get("combat_d_total") or 0
    if report.get("insurance"):
        return (max(0, start_a - combat_count(report.get("losses_a") or {})),
                max(0, start_d - combat_count(report.get("losses_d") or {})))
    turns = report.get("turns") or []
    if not turns:
        return start_a, start_d
    return (turns[-1].get("attackers") or 0, turns[-1].get("defenders") or 0)


def _kept_counts(report: dict, attacker: bool) -> tuple:
    """Сколько осталось от каждой рати: (уцелело, было) — у нас и у врага.

    Одна мера на всю карточку: вся рать (с обозом и тылом) за вычетом
    безвозвратных потерь — ровно тех `losses_*`, что стоят строкой «Потери».
    Раньше строй считался по боевым родам и по последнему ходу боя (там
    выбывшие ещё числились потерями, а потом их выхаживали лекари), а «Итог» —
    по всей рати и только по погибшим: в малом бою два числа спорили друг
    с другом, и «в строю 7 из 10» стояло рядом с «уцелела на 91%».
    """
    total_me = report.get("army_a_total" if attacker else "army_d_total") or 0
    total_foe = report.get("army_d_total" if attacker else "army_a_total") or 0
    lost_me = sum((report.get("losses_a" if attacker else "losses_d") or {}).values())
    lost_foe = sum((report.get("losses_d" if attacker else "losses_a") or {}).values())
    return ((max(0, total_me - lost_me), total_me),
            (max(0, total_foe - lost_foe), total_foe))


def _ranks_card_lines(report: dict, attacker: bool) -> list[str]:
    """Рати сторон цветными клетками: сколько уцелело из ушедших в поход.

    Счёт тот же, что в «Итог»е, — та же рать и те же безвозвратные потери,
    — поэтому об одной стороне в карточке говорится одним числом, а не двумя.
    Обе рати стояли в одной строке через «·» и уезжали вправо: на телефоне это
    переносилось и читалось кашей, поэтому у каждой рати своя строка. Нет в
    отчёте числа рати (у орды) — нет и строк: считать нечего.
    """
    (left_me, all_me), (left_foe, all_foe) = _kept_counts(report, attacker)
    if not all_me or not all_foe:
        return []
    return headed("⚔ Рать:", [
        "наш {} из {} {}".format(left_me, all_me, _squares(left_me / all_me)),
        "вражий {} из {} {}".format(left_foe, all_foe, _squares(left_foe / all_foe)),
    ]).splitlines()


def battle_card(report: dict, attacker: bool, city_name: str = "", owner: str = "",
                loot_pending: bool = False) -> str:
    """Карточка боя — то, что игрок читает сразу после сечи.

    Это экран, а не летопись: исход, причина, силы, стена, строй цветными
    клетками, свои и чужие потери, добыча и итог — десяток строк вместо
    тридцати шести. Ни фаз, ни ходов: этих чисел игрок
    не решает, а места они занимают больше, чем потери и добыча вместе. Работа
    лучников не вынесена отдельной строкой: она названа долей убыли того строя,
    который проредила, — в картине фаз разбора. Всё, что здесь не названо,
    осталось движку и «Разбору боя» за кнопкой — там те же самые факты лежат
    подробно, и ни один из них не потерян.
    """
    city_name = city_name or "Городище"
    lines = [_battle_verdict(report, attacker, city_name, owner)]
    # Причина — целиком: она уже собрана из решавших фактов (перевес и на каком
    # ходу дрогнули) и в редком случае переносится на вторую строку. Брать от
    # неё только первую строку нельзя: тогда «на 14-м ходу» терялось ровно
    # в тех боях, где причина длиннее одного довода.
    if report.get("turns"):
        lines += _verdict_reason(report, attacker)
    plan = _plan_line(report, attacker)
    if plan:
        lines.append(plan)
    lines.append(_forces_line(report, attacker))
    wall = _wall_line(report)
    if wall:
        lines.append(wall)
    ranks = _ranks_card_lines(report, attacker)
    lines += ranks
    losses_key = "losses_a" if attacker else "losses_d"
    lines += _loss_lines(report.get(losses_key), report.get("saved_a" if attacker
                                                            else "saved_d"))
    # Чужой убыток — рядом со своим: без него игрок читал только свою цену боя.
    lines += _enemy_loss_lines(report, attacker)
    total = report.get("army_a_total" if attacker else "army_d_total")
    if total and not _is_undefended(report):
        # Числа уцелевших стоят строкой «Рать» выше — здесь только процент
        # и то, что было после сечи. Нет строки (у орды рати нет) — числа
        # переезжают сюда: без них об исходе нечего сказать.
        lines.append(_survival_line(total, report.get(losses_key, {}),
                                    _pursuit_clause(report, attacker),
                                    counts=not ranks))
    elif total and attacker and not report.get("losses_a"):
        # Город сдался без боя: «уцелела на 100%» звучало бы насмешкой над
        # событиями — рать просто вошла, и это и есть её итог.
        lines.append("⚔ Рать вошла в город целым строем — {} {}.".format(
            total, _ru_plural(total, "воин", "воина", "воинов")))
    # Добыча — одной строкой на весь обоз. Защитник видит её только когда
    # город пал: нечего говорить об увозе тому, кто устоял.
    loot = report.get("loot") or {}
    if loot and (attacker or report.get("won")):
        head = "📦 Увезено из казны" if not attacker else (
            "📦 Обоз везёт добычу" if loot_pending else "📦 Добыча сдана на склад")
        sign = "−" if not attacker else "+"
        note = "сдаст по возвращении рати" if (attacker and loot_pending) else ""
        lines += _loot_lines(head, ["{} {}{}".format(RES_NAMES.get(r, r), sign, v)
                                    for r, v in loot.items()], note)
    if report.get("slaves"):
        n = report["slaves"]
        lines.append("⛓ В полон {} {} {}".format(
            "уведено" if attacker else "угнано", n,
            plural(n, "житель", "жителя", "жителей")) + ".")
    return "\n".join(lines)


def format_for_attacker(report: dict, city_name: str, owner: str,
                        loot_pending: bool = False) -> str:
    city_name = city_name or "Городище"
    # loot_pending: трофеи ещё в пути с обозом — их начислят по возвращении рати.
    loot_head = "📦 Обоз везёт добычу" if loot_pending else "📦 Добыча сдана на склад"
    loot_tail = "сдаст по возвращении рати" if loot_pending else ""
    # Город без защитников: победа без боя — без расстановки, начала боя и потерь.
    if _is_undefended(report):
        verdict = _battle_verdict(report, True, city_name, owner)
        lines = [verdict, f"Наши силы: {ceil(report['power_a'])} | Оборона: нет защитников"]
        if report.get("army_a_total"):
            n = report["army_a_total"]
            lines.append("⚔ Рать вошла в город целым строем — {} {}.".format(
                n, _ru_plural(n, "воин", "воина", "воинов")))
        if report.get("loot"):
            lines += _loot_lines(loot_head, ["{} +{}".format(RES_NAMES.get(r, r), v)
                                             for r, v in report["loot"].items()],
                                 loot_tail)
        return "\n".join(lines)
    # Вердикт — из общего места: карточка боя и разбор говорят одним голосом.
    verdict = _battle_verdict(report, True, city_name, owner)
    # Разбор — дополнение к карточке, а не второй её экземпляр: исход, причина,
    # силы, потери и добыча уже сказаны в вести, а здесь — то, чего в ней нет:
    # чем бой был задан (условия) и как рати встали.
    lines = [verdict]
    lines += _conditions_lines(report, True)
    lines += _phases_lines(report, True)
    lines += _deployment_lines(report, True)
    return "\n".join(lines)


# Зеркальные строки для защитника, чей город сдали без боя.
_TAKE_NO_BATTLE_D = [
    "Городище «{}» пало без боя.",
    "Створы «{}» распахнулись перед неприятелем: защитников не нашлось.",
    "Над «{}» молчали пустые стены. Неприятель вступил на вал.",
]


def format_for_defender(report: dict, city_name: str) -> str:
    city_name = city_name or "Городище"
    # Город без защитников: враг вошёл без боя — короткое известие о сдаче.
    if _is_undefended(report):
        verdict = _battle_verdict(report, False, city_name, "неприятель")
        lines = [verdict, "Наша оборона: нет защитников · враг: {}".format(
            ceil(report["power_a"]))]
        if report.get("army_a_total"):
            n = report["army_a_total"]
            lines.append("⚔ Рать неприятеля вошла в город — {} {}.".format(
                n, _ru_plural(n, "воин", "воина", "воинов")))
        if report.get("loot"):
            lines += _loot_lines("📦 Потеряно", ["{} −{}".format(RES_NAMES.get(r, r), v)
                                                 for r, v in report["loot"].items()])
        return "\n".join(lines)
    verdict = _battle_verdict(report, False, city_name, "неприятель")
    # Тот же разбор, что и нападающему: то, чего нет в карточке боя — условия
    # и распорядок ратей. Всё остальное защитник уже прочитал в вести.
    lines = [verdict]
    lines += _conditions_lines(report, False)
    lines += _phases_lines(report, False)
    lines += _deployment_lines(report, False)
    return "\n".join(lines)
