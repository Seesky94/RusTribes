# -*- coding: utf-8 -*-
"""Гарантия маршрутизации кнопок.

Каждая Text()-кнопка в main.py обязана нормализоваться в команду, которую
понимает роутер (handle_navigation_command или ветки route_message).
Вариативные символы эмодзи (✍️/✍, ✉️/✉) не должны ломать резолв.
Любая новая кнопка без маршрутизации — падение этого теста.
"""
import ast
import os
import re
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import main as m
import aiosqlite
import db

# Префиксы веток route_message (в нормализованном виде, как их видит роутер).
ROUTER_PREFIXES = [
    "карта ", "разведка ", "атака ", "курган ", "патруль ", "шпионаж ",
    "подмога ", "владение ", "отряд ", "сбор ", "братчина ", "рынок ",
    "продать ", "дань ", "строить ", "улучшить ", "нанять ", "найм ",
    "исследование ", "исследования ", "свиток ", "гарнизон ", "дальше ", "налёт ",
    "грабёж ", "рабы ", "⛏ ", "🏰 ", "👁 ", "🛡 ", "🚩 ",
    "переименовать ", "перенести ", "⚔ встретить ",
    "🏗 улучшить ", "⏳ текущие дела",
    "🏠 вернуть гарнизон", "⚔ всей армией ",
    "⚔ атака ", "⚔ атаковать город ", "⚔ поход ", "⚔ поход всей армией ",
    "⚔ захватить владение ", "⚔ атаковать владение ", "⚔ захватить всей армией ",
    "⚔ захватить отрядом ",
    "💰 грабёж ", "💰 грабёж всей армией ",
    "⛓ рабы ", "⛓ рабы всей армией ",
    "🔥 лагерь ", "разорить лагерь ", "⚔ разорить лагерь ",
    "🛡 подмога ", "🛡 гарнизон всей армией ", "🛡 отправить гарнизон ",
    "рынок выставить ", "рынок купить ",
    "💀 архикурган", "⚔ атаковать архикурган", "⚔ вся армия: архикурган",
    "штурм", "🏳 знамёна",
    "витязь ", "💫 выкупить (12 💠)",
    "перехват ",
    # Крепость братчины: на карте она стоит под своим именем, в меню братчины —
    # ступенью («🏯 На Заставу», «🏯 В Кремль»), а кнопки Скрижали и строек
    # несут полное имя — роутер ведёт всё это по метке крепости.
    "крепость ", "🏯 ",
]

SPECIAL = {"назад", "домой", "исследовать", "курганы", "меню", "главная", "все",
           "🏠 вернуть все гарнизоны",
           "витязи", "⚔ витязи", "дружина", "⚔ дружина", "✅ да, выкупить",
           "караваны", "🐎 караваны", "походы", "🗺 походы",
           "🧿 артефакты", "артефакты", "бонусы", "⚡ бонусы",
           # Состав штурма Архикургана открывается без координат — кнопка
           # «⚔ Выбрать войско» на карточке орды (у лагеря — та же метка,
           # но с координатами, и её ведёт ветка «⚔ выбрать войско X Y»).
           "⚔ выбрать войско", "выбрать войско", "⚔ выбрать отряд", "выбрать отряд"}
# «все» обрабатывается отдельной веткой route_message: ответ на «Сколько распустить?»
# (кнопка kb_dismiss) или подсказка вне контекста роспуска.
# Команды, которые разобраны отдельными ветками route_message (не префиксом
# и не в TOP_LEVEL_COMMANDS): рынок, переименование и перенос города, ник.
HANDLED_EXTRA = {"рынок", "здания", "экспансия", "переименовать", "перенести", "ник"}


def _extract_buttons(src: str) -> list:
    """Все строковые литералы Text("...") из main.py (включая динамические)."""
    tree = ast.parse(src)
    labels = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "Text":
            if node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str):
                labels.append(node.args[0].value)
    return labels


def _subst(label: str) -> str:
    """Заменяет плейсхолдеры динамических кнопок примерами."""
    s = label
    for _ in range(20):
        if "{}" not in s:
            break
        s = s.replace("{}", "10", 1)
    s = re.sub(r"\{[a-z_]+\}", "10", s)
    return s


def is_routable(label: str) -> bool:
    raw = label
    n = m.norm(_subst(label))
    if n in m.TOP_LEVEL_COMMANDS or n in m.MENU_ALIASES or n in SPECIAL or n in HANDLED_EXTRA:
        return True
    if re.fullmatch(r"\d+", n):  # цифровая навигация через menu_select
        return True
    if re.match(r"^\d+ ⛏ ", n):  # пункт списка курганов → menu_select(kurgans)
        return True
    if re.fullmatch(r"[◀▶]? ?владения \d+/\d+ ?[◀▶]?", n):  # листание владений
        return True
    if re.fullmatch(r"[◀▶]? ?журнал \d+/\d+ ?[◀▶]?", n):  # листание журнала
        return True
    if raw.startswith("🏞 "):  # владение на карте → карточка
        return True
    if n.startswith("⚔ "):  # инлайн-кнопка витязя: «⚔ Хотен» → детали
        from game.heroes import resolve_hero_code
        if resolve_hero_code(n[2:].strip()):
            return True
    return any(n.startswith(p) for p in ROUTER_PREFIXES)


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


async def check_behavioral() -> int:
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_buttons.db")
    await db.init_db()
    va, vb = 999801, 999802
    for vk, name in ((va, "Глава"), (vb, "Воин")):
        await db.create_player(vk, name, "polyane")
        await db.set_coords(vk, 20, 20)
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("UPDATE players SET silver = 30 WHERE vk_id=?", (va,))
        await d.commit()

    # Кнопка «✍️ Создать братчину» (экран «не в братчине») работает.
    out = await send(va, "✍️ Создать братчину")
    assert "название братчины" in out or "братчина создать" in out, out
    print("1. ✍️ Создать братчину (эмодзи-вариант) — работает: OK")

    await send(va, "братчина создать Дружина")
    await send(va, "братчина пригласить {}".format(vb))
    await send(vb, "братчина принять приглашение")
    await send(va, "братчина назначить {} старшина".format(vb))

    # Кнопки главы/старшины в братчине работают (дают подсказки, не «Не понял»).
    out = await send(va, "📤 Выдать")
    assert "братчина выдать" in out, out
    print("2. 📤 Выдать — подсказка формата: OK")
    out = await send(vb, "📜 Свиток для всех")
    # Кнопка спрашивает, какой свиток, — без пересказа команды игроку.
    assert "Какой свиток?" in out and "Не понял" not in out, out
    print("3. 📜 Свиток для всех — спрашивает свиток: OK")
    out = await send(va, "🤝 Дипломатия")
    assert "Дипломатия" in out, out
    print("4. 🤝 Дипломатия — экран дипломатии: OK")
    out = await send(va, "⚔ Объявить войну")
    assert "войной" in out, out
    print("5. ⚔ Объявить войну — спрашивает цель: OK")
    out = await send(va, "🕊 Мир")
    assert "С кем мир" in out, out
    print("6. 🕊 Мир — спрашивает цель: OK")

    # Кнопки настроек и сами команды.
    out = await send(va, "📍 Перенести город — 15 серебра")
    assert "перенести" in out, out
    print("7. 📍 Перенести город — подсказка: OK")
    # Кнопка «✏ Переименовать город» запускает пошаговый ввод имени.
    out = await send(va, "✏ Переименовать город")
    assert "название городища" in out, out
    out = await send(va, "Новый град")
    assert "Новый град" in out, out
    p = await db.get_player(va)
    assert p["city_name"] == "Новый град", p["city_name"]
    print("8. ✏ Переименовать город → ввод имени — работает: OK")
    out = await send(va, "перенести 90 90")
    assert "перенесено" in out, out
    p = await db.get_player(va)
    assert (p["map_x"], p["map_y"]) == (90, 90), (p["map_x"], p["map_y"])
    print("9. «перенести 90 90» за 15 серебра — работает: OK")

    # Перенос города нельзя сделать на особые клетки: Архикурган, углы карты,
    # владения и лагеря ватаг. Город остаётся на месте, серебро не списывается.
    silver_before = (await db.get_player(va))["silver"]
    for cmd, marker in (("перенести 100 100", "Архикурган"),
                        ("перенести 0 0", "угол карты"),
                        ("перенести 199 199", "угол карты")):
        out = await send(va, cmd)
        assert marker in out, (cmd, out)
        p = await db.get_player(va)
        assert (p["map_x"], p["map_y"]) == (90, 90), (cmd, p["map_x"], p["map_y"])
        assert p["silver"] == silver_before, (cmd, p["silver"])
    print("10. Перенос на Архикурган и углы карты — запрещён, серебро цело: OK")

    # Владение и лагерь ватаги на клетке — тоже запрещённые цели.
    import time as _t
    await db.create_wild_estate(70, 70, "pastbishche", 1, int(_t.time()) + 3600)
    out = await send(va, "перенести 70 70")
    assert "владение" in out, out
    await db.spawn_camp(71, 71, 500)
    out = await send(va, "перенести 71 71")
    assert "ватаг" in out, out
    p = await db.get_player(va)
    assert (p["map_x"], p["map_y"]) == (90, 90), (p["map_x"], p["map_y"])
    print("11. Перенос на владение и лагерь ватаги — запрещён: OK")

    # Обычная свободная клетка по-прежнему доступна.
    out = await send(va, "перенести 40 40")
    assert "перенесено" in out, out
    p = await db.get_player(va)
    assert (p["map_x"], p["map_y"]) == (40, 40), (p["map_x"], p["map_y"])
    print("12. «перенести 40 40» на свободную клетку — работает: OK")

    # Кнопка «⚔ Витязи» в разделе «Армия» открывает экран Дружины,
    # детали «витязь <код>» и «Назад» ведут обратно в Армию.
    out = await send(va, "⚔ Витязи")
    assert "Дружина" in out, out
    print("13. ⚔ Витязи — экран дружины: OK")
    out = await send(va, "витязь Хотен")
    assert "Хотен" in out, out
    assert "(hoten)" not in out, out
    print("14. «витязь Хотен» — детали по русскому имени, кода нет: OK")
    # Инлайн-кнопка витязя на экране Дружины открывает его карточку
    # (у неоткрытого — карточка подвига, а не «Не понял команду»).
    out = await send(va, "⚔ Таислава")
    assert "Таислава" in out, out
    assert "Подвиг" in out, out
    print("15. «⚔ Таислава» — инлайн-кнопка открывает карточку витязя: OK")
    out = await send(va, "назад")
    assert "Армия" in out, out
    print("16. «Назад» из витязей — в Армию: OK")
    # Кнопка «⚡ Бонусы» в «Меню» открывает все активные усиления одним
    # списком; «Назад» возвращает в «Меню».
    out = await send(va, "⚡ Бонусы")
    assert "Бонусы" in out and "Артефакты" in out and "Свитки" in out, out
    out = await send(va, "назад")
    assert "Меню" in out, out
    print("17. ⚡ Бонусы — список усилений и «Назад» в меню: OK")
    return 0


def main() -> int:
    src = Path("main.py").read_text(encoding="utf-8")
    src += "\n" + Path("game/messaging.py").read_text(encoding="utf-8")
    for p in sorted(Path("screens").glob("*.py")):
        src += "\n" + p.read_text(encoding="utf-8")
    labels = _extract_buttons(src)
    assert labels, "не нашлось ни одной Text()-кнопки"
    print("Кнопок Text():", len(labels))

    broken = []
    seen = set()
    for label in labels:
        key = _subst(label)
        if key in seen:
            continue
        seen.add(key)
        if not is_routable(key):
            broken.append(label)
    if broken:
        print("Мёртвые кнопки (нет маршрутизации):")
        for b in sorted(broken):
            print("  ", repr(b), "=> norm:", repr(m.norm(_subst(b))))
        return 1

    # Инварианты алиасов: ключи каноничны, norm(ключ) == значение.
    bad_keys = [k for k in m.MENU_ALIASES if m._btn_key(k) != k]
    bad_vals = [k for k, v in m.MENU_ALIASES.items() if m.norm(k) != v]
    if bad_keys or bad_vals:
        print("Сломанные алиасы:", bad_keys, bad_vals)
        return 1

    # Вариативные эмодзи резолвятся так же, как базовые.
    for k, v in m.MENU_ALIASES.items():
        assert m.norm(k) == v

    print("Все кнопки маршрутизируются; алиасы каноничны. OK")
    import asyncio
    rc = asyncio.run(check_behavioral())
    print("Поведенческие проверки: OK")
    return rc


if __name__ == "__main__":
    sys.exit(main())
