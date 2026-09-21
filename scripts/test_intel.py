# -*- coding: utf-8 -*-
"""Донесения о чужом войске: разброс и живые «Походы».

Что стережём:

1. Точных чисел в игре не бывает ни у кого: даже полное развитие даёт ±5%,
   а не 0. Чужая Тайная служба портит доклад, своя Гильдия разведчиков и
   «Ясновидение» — улучшают.
2. Приближение сходится: «всего воинов» равно сумме по родам — доклад один
   и ошибается в одну сторону, а не вразнобой по каждому роду.
3. Живой экран «Походы» показывает состав рати примерным: точного числа
   (1234) в тексте нет, а уровень чужой Тайной службы видно по слову доклада.
4. Доклад говорит живой оценкой: «около тысячи всадников», а не «~1360 (±30%)».
   Процентов в текстах игрока нет ни одного.
5. Груз чужого обоза в «Походах» — тоже на глаз: дозор видит возы, но не
   накладные, поэтому точных чисел добычи на экране не бывает.
"""
import asyncio
import os
import random
import re
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import db
import main as m
from game import intel


def report_note(text: str) -> str:
    """Строка доклада («дозор: счёт на глаз») — своя мера в сводке."""
    for line in text.split("\n"):
        if line.strip().startswith("дозор:"):
            return line.strip()
    return ""


def test_spread_rules():
    """1. Правила разброса: пол 5%, потолок 60%, гильдия против службы."""
    no_guild = intel.intel_spread(0, set())
    assert intel.intel_pct(no_guild) == 32, no_guild
    # Своя Гильдия разведчиков считает точнее: −2.5% за уровень.
    assert intel.intel_spread(1, set()) < no_guild
    for level in range(1, 11):
        assert intel.intel_spread(level, set()) < intel.intel_spread(level - 1, set()), level
    assert intel.intel_pct(intel.intel_spread(10, set())) == 7
    # «Ясновидение» вдвое сужает разброс.
    assert intel.intel_pct(intel.intel_spread(4, {"yasnoglazie"})) == 11
    # Пол 3%: даже полное развитие не даёт точного счёта.
    assert intel.intel_pct(intel.intel_spread(10, {"yasnoglazie"})) == 4
    assert intel.intel_spread(10, {"yasnoglazie"}) >= intel.INTEL_SPREAD_MIN > 0
    # Чужая Тайная служба смущает доклад: +4% за уровень, «Тайная стража» — ещё треть.
    assert intel.intel_spread(0, set(), 1, set()) > no_guild
    assert intel.intel_pct(intel.intel_spread(0, set(), 3, set())) == 32 + 12
    assert (intel.intel_pct(intel.intel_spread(0, set(), 3, {"taynaya_strazha"}))
            > intel.intel_pct(intel.intel_spread(0, set(), 3, set())))
    # Потолок 60%: смутный доклад остаётся докладом, а не выдумкой.
    assert intel.intel_pct(intel.intel_spread(0, set(), 10, set())) == 60
    # Полностью развитый смотрящий против полностью развитой чужой службы
    # с «Тайной стражей»: доклад снова почти слухи.
    muddy = intel.intel_spread(10, set(), 10, {"taynaya_strazha"})
    assert intel.intel_pct(muddy) >= 55, muddy
    assert intel.INTEL_SPREAD_MAX == 0.60
    print("1. разброс: пол 3%, потолок 60%, гильдия точнее, чужая служба — смутнее: OK")


def test_approximation_adds_up():
    """2. Числа доклада сходятся: части и целое — один и тот же множитель."""
    army = {"melee": 1740, "cavalry": 696, "archer": 740, "flying": 445,
            "healer": 200, "priest": 20, "carrier": 2283}
    for spread in (intel.INTEL_SPREAD_MIN, 0.12, 0.28, 0.40, intel.INTEL_SPREAD_MAX):
        for _ in range(50):
            guess, total = intel.approx_army_lines(army, spread)
            assert total == sum(guess.values()), (guess, total)
            assert all(v > 0 for v in guess.values()), guess
            # Ни один род не может разойтись с истиной сильнее разброса
            # (плюс округление шага отчёта).
            for slot, count in army.items():
                assert abs(guess[slot] - count) <= count * spread + max(1, count // 4), \
                    (slot, guess[slot], count, spread)
    # Нули и пустая рать не превращаются в «~1 воина».
    assert intel.approx_army({"melee": 0}, 0.4) == {}
    assert intel.approx_total(0, 0.4) == 0
    # Мелкие отряды не округляются в ничто.
    assert intel.approx_total(3, 0.4) >= 1
    print("2. приближение сходится: части равны целому, пустая рать — пусто: OK")


def test_notes_never_promise_exact():
    """3. Формулировки: ни одно слово доклада не обещает точного счёта.

    Проценты нужны только разработчику (intel_tag/intel_pct) — в живой
    фразе доклада их нет.
    """
    assert intel.intel_note(0.05) == "почти точно"
    assert intel.intel_note(0.30) == "примерно"
    assert intel.intel_note(0.55) == "слухи"
    for spread in (0.0, 0.05, 0.3, 0.6, 1.0):
        tag = intel.intel_tag(spread)
        assert tag.startswith("±") and tag.endswith("%"), tag
        phrase = intel.intel_phrase(spread)
        assert "дозор:" in phrase and "%" not in phrase and "±" not in phrase, phrase
    print("3. слова доклада: «счёт почти в точности» … «больше слухи» — без процентов: OK")


def test_living_estimates():
    """4. Живые оценки: круглые числа словами, а не «~1360 (±30%)»."""
    # Тысячи — словами и по-человечески, и шаг грубеет вместе с разбросом.
    assert intel.living_number(1360, 0.32) == "около тысячи", intel.living_number(1360, 0.32)
    assert intel.living_number(1360, 0.05) == "около 1,4 тысячи"
    assert intel.living_number(1740, 0.20) == "около полутора тысяч"
    assert intel.living_number(3400, 0.20) == "около трёх с половиной тысяч"
    assert intel.living_number(24000, 0.20) == "около 24 тысяч"
    # Сотни и десятки — круглыми числами; мелочь — не «~1 воин».
    assert intel.living_number(348, 0.20) == "около 350"
    assert intel.living_number(995, 0.60) == "около тысячи", "не «около 1000»"
    assert intel.living_number(348, 0.32) == "около 300"
    assert intel.living_number(7, 0.10) == "меньше десятка"
    assert intel.living_number(0, 0.20) == "", "нет войска — нет и строки"
    # Рода зовутся так, как их знает донесение.
    units = intel.living_units({"melee": 1740, "cavalry": 1200, "ranged": 0}, 0.32)
    assert units == ["около двух тысяч пехотинцев", "около тысячи всадников"], units
    assert intel.living_total(1234, 0.32) == "около тысячи воинов"
    assert intel.living_total(0, 0.32) == ""
    print("4. живые оценки: «около тысячи всадников» вместо «~1360 (±30%)»: OK")


def test_cargo_estimates():
    """5. Груз чужого обоза — на глаз: один множитель на доклад, точных нет."""
    true_cargo = {"gold": 3000, "wood": 12400, "grain": 830}
    cargo = intel.approx_cargo(true_cargo, 0.30, random.Random(11))
    assert set(cargo) == set(true_cargo), cargo
    # Один наблюдатель — одна ошибка: все ресурсы сдвинуты одним множителем,
    # а не вразнобой, поэтому отношения между ними сохраняются.
    k = cargo["gold"] / true_cargo["gold"]
    for key, true_value in true_cargo.items():
        assert abs(cargo[key] / true_value - k) < 0.06, (key, cargo, k)
    # Груз сходится с истиной в пределах доклада.
    assert 0.7 * 3000 <= cargo["gold"] <= 1.3 * 3000, cargo
    # Пустой обоз так и называется: нет груза — нет и строк.
    assert intel.approx_cargo({}, 0.3) == {}
    assert intel.approx_cargo({"silver": 0}, 0.3) == {}
    # Слова груза — по-человечески, и процентов в них не бывает.
    words = intel.living_cargo({"gold": 300, "wood": 2000, "grain": 7}, 0.60)
    assert words == ["около 300 золота", "около двух тысяч дерева",
                     "меньше десятка еды"], words
    assert not any(ch in " ".join(words) for ch in "%±~"), words
    print("5. груз обоза: «около 300 золота» вместо «золото ×290»: OK")


async def _done():
    """Заглушка вместо отправки в VK: тесту нужен только текст вести."""
    return True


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


# Слова тысяч из game.intel в числа: «трёх тысяч» → 3.
_TY_ORDER = {"тысячи": 1, "двух": 2, "трёх": 3, "четырёх": 4, "пяти": 5,
             "шести": 6, "семи": 7, "восьми": 8, "девяти": 9}


def _ty_count(word: str) -> int:
    """Слово или цифра в число: «трёх» → 3, «13» → 13."""
    return int(word) if word.isdigit() else _TY_ORDER.get(word, 0)


def parse_living(text: str) -> int:
    """Живая оценка обратно в число: «около двух тысяч» → 2000, «около 350» → 350.

    Нужна проверке, чтобы сверить показанный на экране груз с истинным.
    """
    text = text.replace("около ", "").strip()
    if text.startswith("меньше десятка"):
        return 5
    if text in ("тысячи", "полутора тысяч"):
        return 1000 if text == "тысячи" else 1500
    half = re.fullmatch(r"(\S+) с половиной тысяч", text)
    if half:
        return _ty_count(half.group(1)) * 1000 + 500
    thousand = re.fullmatch(r"(\S+) тысяч", text)
    if thousand:
        return _ty_count(thousand.group(1)) * 1000
    tenth = re.fullmatch(r"(\d+),(\d) тысячи", text)
    if tenth:
        return int(tenth.group(1)) * 1000 + int(tenth.group(2)) * 100
    return int(text)


async def live_marches():
    """6. «Походы»: состав рати и груз обоза — примерные, а не точные."""
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_intel.db")
    await db.init_db()
    viewer, foe = 999701, 999702

    await db.create_player(viewer, "Дозорный", "polyane")
    await db.set_coords(viewer, 55, 55)
    await db.start_construction(viewer, "scout_guild", 1, 1)
    await db.finish_constructions(viewer, 2)

    await db.create_player(foe, "Недруг", "slovene")
    await db.set_coords(foe, 58, 55)
    await db.add_army(foe, "melee", 1234)
    import time
    await db.start_march(foe, 55, 55, {"melee": 1234}, int(time.time()) + 600, kind="attack")

    out = await send(viewer, "походы")
    assert "Рать «Недруг»" in out, out
    assert "дозор:" in out and "воинов" in out, out
    # Точного числа не видно: дозор называет живой оценкой — и ни процента,
    # ни тильды, ни точного счёта в тексте нет.
    import re
    assert "1234" not in out, out
    assert "%" not in out and "±" not in out and "~" not in out, out
    assert "всего около" in out and "• около" in out, out
    seen_total = re.search(r"всего (около .+?) воинов", out)
    assert seen_total, out
    total_phrase = seen_total.group(1)
    assert re.search(r"(\d+|тысяч|сотен|десятк)", total_phrase), total_phrase
    print("6. «Походы»: 1234 воина показаны живой оценкой ({}): OK".format(total_phrase))
    print("   " + out.split("Рать «Недруг»")[1].split("прибудет")[0].strip().replace("\n", "\n   "))

    # 7. Чужая Тайная служба смущает доклад: слово доклада грубеет, а числа
    # округляются крупнее — «около тысячи» вместо мелочного «около 900».
    before = report_note(out)
    await db.start_construction(foe, "antispy_guild", 10, 1)
    await db.finish_constructions(foe, 2)
    out2 = await send(viewer, "походы")
    after = report_note(out2)
    assert after != before and "счёт грубый" in after, (before, after)
    coarse = re.search(r"всего (около .+?) воинов", out2).group(1)
    # Смутному докладу круглый шаг: сотни — сотнями, тысячи — тысячами.
    assert re.fullmatch(r"около [1-9]00|около (тысячи|полутора тысяч|двух тысяч)", coarse), coarse
    print("7. Тайная служба ур. 10 у недруга: доклад грубее ({} → {} · {}): OK".format(
        before, after, coarse))

    # 8. Предупреждение «идёт рать» тоже примерное — и с разбросом.
    import aiosqlite
    from game import meet, messaging
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("UPDATE marches SET alerted = 0 WHERE vk_id = ?", (foe,))
        await d.commit()
    caught = []
    original = messaging.notify
    messaging.notify = lambda vk_id, text, **kw: caught.append((vk_id, text)) or _done()
    try:
        sent = await meet.alert_incoming()
    finally:
        messaging.notify = original
    assert sent >= 1, sent
    war = next((text for vk_id, text in caught if int(vk_id) == viewer), "")
    assert "идёт рать" in war, war
    assert "дозор:" in war and "около" in war, war
    assert "1234" not in war and "%" not in war, war
    print("8. весть «на город идёт рать»: состав примерный, разброс виден: OK")
    print("   " + war.splitlines()[1])

    # 9. Груз чужого каравана в «Походах» — тоже на глаз: дозор видит возы,
    # но не накладные, поэтому точных «3000 золота, 12400 дерева» не бывает.
    await db.schedule_transfer(foe, 56, 55,
                               {"gold": 3000, "wood": 12400, "grain": 830},
                               int(time.time()) + 600)
    out3 = await send(viewer, "походы")
    caravan = next((ln.strip() for ln in out3.split("\n")
                    if ln.strip().startswith("груз:")), "")
    assert caravan, out3
    for exact in ("3000", "12400", "830"):
        assert exact not in out3, (exact, out3)
    shown = {word: phrase for phrase, word
             in re.findall(r"(около \S[^,·]*?) (золота|дерева|еды)", caravan)}
    assert set(shown) == {"золота", "дерева", "еды"}, shown
    spread = intel.spread_of(await intel.viewer_intel(viewer))
    for key, true_value, word in (("gold", 3000, "золота"), ("wood", 12400, "дерева"),
                                 ("grain", 830, "еды")):
        seen = parse_living(shown[word])
        # Оценка лежит в разбросе доклада, с поправкой на его же грубое округление.
        assert abs(seen - true_value) <= spread * true_value + 600, (key, seen, spread)
    print("9. «Походы»: груз каравана показан оценкой ({}): OK".format(caravan))


def test_report_is_stable():
    """10. Доклад не перебрасывается на каждом открытии экрана.

    Иначе игрок открывал бы «Походы» или карточку города десятки раз и
    усреднял оценки до точного счёта — а дозор затем и на глаз, чтобы числа
    не выдавали чужую рать до воина. Жребий доклада один на час и на цель.
    """
    army = {"melee": 1740, "cavalry": 696, "ranged": 740, "flying": 445,
            "healer": 200, "caster": 20, "carrier": 2283}
    seen = {tuple(sorted(intel.approx_army_lines(
        army, 0.03, rng=intel.report_rng("city", 42))[0].items()))
        for _ in range(12)}
    assert len(seen) == 1, "один и тот же доклад обязан быть одинаковым"

    # Жребий — на цель, а не на смотрящего: братчина разведчиков не усреднит
    # доклад сообща, а разные города считаются своими жребиями.
    per_target = {intel.approx_total(5000, 0.20, rng=intel.report_rng("city", target))
                  for target in range(40)}
    assert len(per_target) > 5, per_target

    # Час в ключе: доклад обновляется сам, но не на каждом нажатии.
    import time as _time
    real_time = _time.time
    try:
        _time.time = lambda: 1_000_000.0
        first = intel.report_rng("city", 42).random()
        _time.time = lambda: 1_000_000.0 + 3600
        later = intel.report_rng("city", 42).random()
    finally:
        _time.time = real_time
    assert first != later, "через час слух должен обновиться"

    # Вот что даёт свободный жребий: усреднение сорока взглядов точнее одного.
    random.seed(5)
    rolls = [intel.approx_total(5000, intel.INTEL_SPREAD_MIN) for _ in range(40)]
    assert abs(sum(rolls) / len(rolls) - 5000) < abs(rolls[0] - 5000)
    print("10. доклад стабилен на час и на цель: усреднить его нельзя — OK")


def main():
    test_spread_rules()
    test_approximation_adds_up()
    test_notes_never_promise_exact()
    test_living_estimates()
    test_cargo_estimates()
    test_report_is_stable()
    asyncio.run(live_marches())
    print("\nДОНЕСЕНИЯ: ПРОВЕРКИ ПРОЙДЕНЫ")


if __name__ == "__main__":
    main()
