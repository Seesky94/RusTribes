# -*- coding: utf-8 -*-
"""Отчёты полевых боёв: в поле нет ни города, ни стен.

Встречный бой, вылазка, деблокада и перехват идут в чистом поле, но обе стороны
читали осадные формулировки: защитник — «Защита городища «X» пала», «защитники
замерли на валу», «натиск штурмующих захлебнулся», «лекари уносят раненых
с вала». У рати в поле нет ни вала, ни посада, ни ворот, поэтому отчёт должен
говорить про поле.

Проверяем:
  1. вердикт полевого боя — про поле и назван своим именем (встречный бой,
     вылазка, деблокада, перехват), а не про городище;
  2. во всём полевом отчёте — обеим сторонам — нет осадных слов ни в зачине,
     ни в летописи ходов, ни в концовке;
  3. силы подписаны как «Наша рать» / «рать врага»: «оборона врага» в поле
     читалась бы про стену, которой нет;
  4. осадный отчёт не пострадал: у города те же вердикты, вал и приступ на месте;
  5. живьём — вылазка: осаждённый читает разбор своей вылазки, осаждающий —
     о том же поле со своей стороны (раньше ему доставался чужой отчёт, где
     «Городище взято приступом»);
  6. живьём — встречный бой: обе стороны получают полный отчёт в летопись
     и кнопку «📜 Разбор боя» к короткому извещению.
"""
import asyncio
import json
import os
import re
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import aiosqlite

import db
import main as m
from game import battle as b
from game.meet import process_meetings, try_meet

# Осадные слова: в поле их быть не должно. «Свалка» сюда не попадает — \bвал
# не срабатывает на «свалке», а «валом» и «валу» ловятся.
SIEGE_WORDS = re.compile(
    r"\b(вал\w*|стен\w*|стен|частокол\w*|приступ\w*|осад\w*|осажд\w*|осаждающ\w*|"
    r"городищ\w*|город\w*|башн\w*|детин\w*|ворот\w*|сдал\w*)", re.IGNORECASE)

FIELD_KINDS = ("meet", "sortie", "relief", "intercept")
HEADS = {"meet": "Встречный бой", "sortie": "Вылазка",
         "relief": "Деблокада", "intercept": "Перехват"}


def _report(kind, power_a=12000, power_d=9000, place=(40, 40), **kw):
    """Полевой бой заданной мощи. Мощь подбираем составом, а не множителями."""
    scale = max(1, power_a // 120)
    scale_d = max(1, power_d // 120)
    return b.resolve_pvp(
        {"melee": 40 * scale, "cavalry": 8 * scale, "ranged": 12 * scale,
         "flying": 3 * scale},
        {"carrier": 6 * scale, "healer": 2 * scale, "caster": 1 * scale},
        {"melee": 40 * scale_d, "cavalry": 8 * scale_d, "ranged": 12 * scale_d},
        0, march_kind=kind, field=True, place=place, **kw)


def test_verdicts_are_about_the_field():
    """Вердикт полевого боя называет бой и говорит про поле, а не про город."""
    for kind in FIELD_KINDS:
        head = HEADS[kind]
        for stronger in (True, False):
            report = _report(kind, 30000 if stronger else 6000, 9000)
            a = b.format_for_attacker(report, "поле у (40,40)", "Враг").splitlines()[0]
            d = b.format_for_defender(report, "поле у (40,40)").splitlines()[0]
            assert head in a and head in d, (kind, stronger, a, d)
            assert "Городище" not in a and "Городище" not in d, (kind, a, d)
            assert "поле" in a and "поле" in d, (kind, a, d)
            # Проигравший не читает, что он победил.
            won = report["won"]
            if won:
                assert "поле осталось за нами" in a, (kind, a)
                assert "не удержали поле" in d, (kind, d)
            else:
                assert "поле осталось за неприятелем" in a, (kind, a)
                assert "мы удержали поле" in d and "не удержали" not in d, (kind, d)
    print("1. вердикт полевого боя — про поле: OK")


def test_no_siege_words_in_field_reports():
    """Ни зачин, ни летопись, ни концовка полевого отчёта не поминают осаду."""
    import random as rnd
    checked = 0
    for kind in FIELD_KINDS:
        for seed in range(25):
            rnd.seed(seed)
            report = _report(kind, 4000 + seed * 900, 3000 + (seed % 7) * 1100,
                             place=(40 + seed, 40 + (seed % 5)))
            for side, text in (("A", b.format_for_attacker(report, "поле", "Враг")),
                               ("D", b.format_for_defender(report, "поле"))):
                for line in text.splitlines():
                    hit = SIEGE_WORDS.search(line)
                    assert not hit, (kind, side, hit.group(0), line)
                    checked += 1
    assert checked > 300, checked
    print("2. в полевом отчёте нет осадных слов ({} строк проверено): OK".format(checked))


def test_forces_are_named_by_field():
    """Силы в поле — «Наша рать» и «рать врага», в осаде — «оборона».

    Строка сил живёт в карточке боя: разбор говорит только о том, чем бой был
    задан и как рати встали.
    """
    field = _report("meet")
    a = b.battle_card(field, True, "поле", "Враг")
    d = b.battle_card(field, False, "поле", "неприятель")
    assert "рать врага" in a and "оборона врага" not in a, a
    assert "Наша рать" in d and "Наша оборона" not in d, d
    siege = b.resolve_pvp({"melee": 40}, {}, {"melee": 40}, 2, march_kind="attack")
    a2 = b.battle_card(siege, True, "Муром", "Фёдор")
    d2 = b.battle_card(siege, False, "Муром", "неприятель")
    assert "оборона врага" in a2, a2
    assert "Наша оборона" in d2, d2
    # А в разборе есть распорядок ратей — и ни одной чужой подписи сил.
    for rep, side in ((b.format_for_attacker(field, "поле", "Враг"), "a"),
                      (b.format_for_defender(field, "поле"), "d")):
        assert "🧭 Расстановка рати:" in rep, rep
        assert "Наши силы:" not in rep and "Наша оборона:" not in rep, rep
    print("3. силы подписаны по месту боя: OK")


def test_siege_report_still_siege():
    """Осадный отчёт не испортили: вал, приступ и вердикт про городище на месте."""
    strong = b.resolve_pvp({"melee": 200, "cavalry": 40}, {}, {"melee": 30}, 3,
                           march_kind="attack", siege_train=True,
                           def_resources={"grain": 4000})
    a = b.format_for_attacker(strong, "Муром", "Фёдор")
    d = b.format_for_defender(strong, "Муром")
    assert "взято приступом" in a, a
    assert "Защита городища «Муром» пала" in d, d
    weak = b.resolve_pvp({"melee": 20}, {}, {"melee": 200}, 3, march_kind="attack")
    dw = b.format_for_defender(weak, "Муром")
    assert "устояла — приступ отбит" in dw, dw
    assert "Стена ур. 3" in a, a
    print("4. осадный отчёт остался осадным: OK")


# ---------- живые бои ----------

CITY, SIEGER, RELIEF, ENEMY = 700101, 700102, 700103, 700104
CITY_POS = (40, 40)


class Msg:
    def __init__(self, vk_id, text=""):
        self.from_id = str(vk_id)
        self.text = text
        self.answers = []
        self.keyboards = []

    async def answer(self, text, **kwargs):
        self.answers.append(text)
        self.keyboards.append(kwargs.get("keyboard") or "")


def kb_labels(kb) -> list:
    """Надписи на кнопках клавиатуры (в JSON они лежат с \\u-эскейпами)."""
    try:
        rows = json.loads(kb).get("buttons", [])
    except Exception:
        return []
    return [b.get("action", {}).get("label", "") for row in rows for b in row]


async def fresh():
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_field_reports.db")
    await db.init_db()
    for vk, name, pos in ((CITY, "Осаждённый", CITY_POS), (SIEGER, "Осаждающий", (38, 40)),
                          (RELIEF, "Помощь", (30, 40)), (ENEMY, "Враг", (30, 35))):
        await db.create_player(vk, name, "polyane")
        await db.set_coords(vk, pos[0], pos[1])


async def clear_armies(*vks):
    async with aiosqlite.connect(db.DB_PATH) as d:
        for vk in vks:
            await d.execute("DELETE FROM armies WHERE vk_id=?", (vk,))
        await d.commit()


async def test_live_sortie_reports():
    """Вылазка: у каждой стороны свой разбор боя в поле."""
    await fresh()
    await clear_armies(CITY, SIEGER)
    # Город осаждён, в городе — гарнизон, который и делает вылазку.
    await db.add_army(SIEGER, "melee", 400)
    await db.create_siege(SIEGER, CITY, CITY_POS[0], CITY_POS[1], {"melee": 400},
                          int(time.time()), int(time.time()) + 6 * 3600, 100)
    await db.add_army(CITY, "melee", 60)
    march = await db.start_march(CITY, CITY_POS[0], CITY_POS[1],
                                 {"melee": 60}, int(time.time()), kind="sortie")
    await m.resolve_sortie(dict(march))

    city_hist = await db.get_history(CITY)
    sieger_hist = await db.get_history(SIEGER)
    assert city_hist and city_hist[0]["kind"] == "sortie", city_hist
    assert sieger_hist and sieger_hist[0]["kind"] == "sortie", sieger_hist
    city_text = city_hist[0]["full_text"] or ""
    sieger_text = sieger_hist[0]["full_text"] or ""
    assert city_text and sieger_text, (city_text, sieger_text)
    # Осаждённый — сторона вылазки: его отчёт про свою рать и своё поле.
    assert "Вылазка" in city_text.splitlines()[0], city_text
    # Осаждающий — вторая сторона того же боя, и той же сечи, а не чужой победы.
    assert "Вылазка" in sieger_text.splitlines()[0], sieger_text
    assert "Городище" not in sieger_text, sieger_text
    assert not SIEGE_WORDS.search(sieger_text), \
        SIEGE_WORDS.search(sieger_text).group(0)
    # В разборе у обеих сторон — распорядок ратей, а исход и силы несут вести:
    # их короткое извещение приходит обеим сторонам, и обе читают свой бой.
    for text in (city_text, sieger_text):
        assert "🧭 Расстановка рати:" in text, text
    for vk, own in ((CITY, "Наши силы"), (SIEGER, "Наша рать")):
        notes = [r["text"] for r in await db.get_notifications(vk)]
        assert any(own in n for n in notes), (vk, own, notes)
    notes = [r["text"] for r in await db.get_notifications(CITY)]
    assert any("Вылазка" in n or "вылазк" in n.lower() for n in notes), notes
    print("5. вылазка: у обеих сторон свой полевой отчёт: OK")


A, B = 700201, 700202
A_POS, B_POS = (30, 35), (40, 40)


async def test_live_meet_reports():
    """Встречный бой: обе стороны получают полный отчёт и кнопку к нему."""
    await fresh()
    A_, B_ = A, B
    for vk, name, pos in ((A_, "Враг", A_POS), (B_, "Оборона", B_POS)):
        await db.create_player(vk, name, "polyane")
        await db.set_coords(vk, pos[0], pos[1])
    await clear_armies(A_, B_)
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("UPDATE buildings SET level=3 WHERE vk_id=? AND code='scout_guild'",
                        (B_,))
        await d.commit()
    await db.set_army(A_, {"melee": 300, "ranged": 120})
    moved = await db.get_army(A_)
    await db.add_army_multi(A_, {s: -c for s, c in moved.items()})
    now = int(time.time())
    await db.start_march(A_, B_POS[0], B_POS[1], moved, now + 600, kind="attack")
    await db.set_army(B_, {"melee": 60, "ranged": 40})
    await try_meet(Msg(B_), dict(await db.get_player(B_)))

    # Клавиатуру уведомление передаёт в VK, а в «Вести» кладётся только текст,
    # поэтому подслушиваем сам вызов notify: так видно и кнопку.
    import game.messaging as messaging
    sent = []
    original = messaging.notify

    async def spy(vk_id, text, kind="general", keyboard=None):
        sent.append((int(vk_id), text, keyboard or ""))
        return await original(vk_id, text, kind=kind, keyboard=keyboard)

    messaging.notify = spy
    clash = None
    try:
        for t in range(0, 900, 5):
            if await process_meetings(now + t):
                clash = t
                break
    finally:
        messaging.notify = original
    assert clash is not None, "рати не сошлись"

    for vk in (A_, B_):
        hist = await db.get_history(vk)
        meet = next((h for h in hist if h["kind"] == "meet"), None)
        assert meet, (vk, hist)
        text = meet["full_text"] or ""
        assert "Встречный бой" in text.splitlines()[0], (vk, text)
        assert not SIEGE_WORDS.search(text), (vk, SIEGE_WORDS.search(text).group(0))
        assert "🧭 Расстановка рати:" in text, (vk, text)
        # Короткое извещение несёт кнопку на полный отчёт — и кнопка рабочая:
        # её номер совпадает с записью в летописи.
        my = [(t, kb_labels(kb)) for v, t, kb in sent if v == vk]
        assert my, (vk, sent)
        # В коротком извещении — карточка боя со своим вердиктом и силами
        # своей стороны: в поле это «рать врага» у одной и «наша рать» у второй.
        assert "Встречный бой" in my[-1][0], my
        labels = [lab for _, labs in my for lab in labs]
        assert any("Разбор боя" in lab for lab in labels), my
        assert any(lab.endswith(str(meet["id"])) for lab in labels if "Разбор боя" in lab), my
        assert "Встречный бой" in my[-1][0], my
    print("6. встречный бой: полный отчёт и кнопка у обеих сторон: OK")


RAIDER, TRADER = 700301, 700302


async def test_live_intercept_reports():
    """Перехват: набег и его жертва читают свой бой, и жертве тоже приходит весть."""
    await fresh()
    for vk, name, pos in ((RAIDER, "Дозорный", (30, 35)), (TRADER, "Купец", (30, 30))):
        await db.create_player(vk, name, "polyane")
        await db.set_coords(vk, pos[0], pos[1])
    await clear_armies(RAIDER, TRADER)
    # Рать купца в пути — её и догоняет конница.
    await db.add_army(TRADER, "melee", 120)
    army = await db.get_army(TRADER)
    await db.add_army_multi(TRADER, {s: -c for s, c in army.items()})
    target = await db.start_march(TRADER, 60, 60, army, int(time.time()) + 4000,
                                  kind="attack")
    await db.add_army(RAIDER, "cavalry", 260)
    raid = await db.start_march(RAIDER, 30, 30, {"cavalry": 260},
                                int(time.time()) - 1, kind="intercept",
                                target_kind="march", target_id=target["id"])

    import game.messaging as messaging
    sent = []
    original = messaging.notify

    async def spy(vk_id, text, kind="general", keyboard=None):
        sent.append((int(vk_id), text, kb_labels(keyboard or "")))
        return await original(vk_id, text, kind=kind, keyboard=keyboard)

    from game.intercept import resolve_intercept
    messaging.notify = spy
    try:
        await resolve_intercept(dict(raid))
    finally:
        messaging.notify = original

    for vk in (RAIDER, TRADER):
        hist = await db.get_history(vk)
        entry = next((h for h in hist if h["kind"] == "intercept"), None)
        assert entry, (vk, hist)
        text = entry["full_text"] or ""
        assert "Перехват" in text.splitlines()[0], (vk, text)
        assert not SIEGE_WORDS.search(text), (vk, SIEGE_WORDS.search(text).group(0))
        my = [(t, labs) for v, t, labs in sent if v == vk]
        assert my, (vk, sent)
        assert any("Разбор боя" in lab for _, labs in my for lab in labs), my
    # Жертва узнаёт о бое: раньше набег не удавался — и ей не писали вовсе.
    victim_notes = [t for v, t, _ in sent if v == TRADER]
    assert any("Набег отбит" in t or "разбита" in t for t in victim_notes), victim_notes
    print("7. перехват: свой отчёт обеим сторонам, жертва извещена: OK")


async def run():
    test_verdicts_are_about_the_field()
    test_no_siege_words_in_field_reports()
    test_forces_are_named_by_field()
    test_siege_report_still_siege()
    await test_live_sortie_reports()
    await test_live_meet_reports()
    await test_live_intercept_reports()
    print("\nВсе проверки полевых отчётов пройдены.")


if __name__ == "__main__":
    asyncio.run(run())
