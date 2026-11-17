# -*- coding: utf-8 -*-
"""Свёртка однотипных вестей: ночь набегов и раскопок — одна строка дня.

1. Два набега за день — одна весть: числа и потери сложены, непрочитанная
   весть одна, а не две.
2. Весть дня кончается вместе с днём: назавтра у набега своя строка.
3. Курганы копятся так же, а находка (артефакт, оберег) идёт своей вестью —
   в свёртке она потерялась бы между цифрами.
4. «Разобрать набеги» раскрывает каждый случай из летописи.
5. Разовые вести (стройка) остаются отдельными строками и не тонут в свёртке.
6. Кнопки «Разобрать набеги» и «Разобрать курганы» доходят до летописи
   с любого экрана: значок «⛏» не должен уводить в карточку кургана.
"""
import asyncio
import json
import os
import sys
import tempfile
import time
from pathlib import Path

os.environ.setdefault("PYTHONIOENCODING", "utf-8")
os.environ["MY_RPG_SILENT"] = "1"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import aiosqlite

import db
from game import digest
from screens.news import send_digest_details, send_notifications_menu

VK = 995001


class _Msg:
    """Заглушка сообщения: собирает ответы и подписи кнопок."""

    def __init__(self, vk=0, text=""):
        self.from_id = str(vk)
        self.text = text
        self.answers = []
        self.buttons = []
        self.kb = []

    async def answer(self, text, **kwargs):
        self.answers.append(text)
        raw = kwargs.get("keyboard") or {}
        data = json.loads(raw) if isinstance(raw, str) else raw
        self.kb.append(data or {})
        self.buttons.append([b["action"]["label"]
                             for row in data.get("buttons", []) for b in row])


def _raid(won, losses=None, loot=None):
    return {"won": won, "losses": losses or {}, "loot": loot or {},
            "raid_power": 100, "defense": 150}


def _dig(report):
    return report


async def sql(query, params=()):
    async with aiosqlite.connect(db.DB_PATH) as conn:
        await conn.execute(query, params)
        await conn.commit()


async def main():
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_digest.db")
    await db.init_db()
    await db.create_player(VK, "Сторож", "polyane")
    player = dict(await db.get_player(VK))

    # 1. Два набега за день — одна весть, числа сложены.
    await digest.raid(VK, "Тестград", _raid(True, {"melee": 4}, {}))
    await digest.raid(VK, "Тестград", _raid(False, {"carrier": 2}, {"grain": 340}))
    rows = await db.get_notifications(VK)
    assert len(rows) == 1, [r["text"] for r in rows]
    text = rows[0]["text"]
    assert "Набеги ватаги на «Тестград» за день: 2" in text, text
    assert "1 отбит" in text and "1 прорвался" in text, text
    assert "еда 340" in text, text
    assert "пехота −4" in text and "обозник" in text, text
    assert await db.unread_notifications_count(VK) == 1, "свёртка — одна весть"
    assert "👁" not in text
    print("1. два набега — одна весть дня:\n{}".format(text))

    # 2. Назавтра — своя строка: весть дня кончается вместе с днём.
    await sql("UPDATE notifications SET created_at = created_at - 86400")
    await digest.raid(VK, "Тестград", _raid(True))
    rows = await db.get_notifications(VK)
    assert len(rows) == 2, [r["text"] for r in rows]
    assert "за день: 1 " in rows[0]["text"], rows[0]["text"]
    print("2. новый день — новая весть: OK")

    # 3. Курганы копятся так же, а находка идёт своей вестью. В чат они не
    #    пишутся вовсе: место отчёта — «Текущие дела», а не десяток сообщений
    #    с растущим числом раскопок.
    from game import messaging as _messaging
    digs_sent = []
    _real = _messaging.push

    async def _spy(vk_id, text, kind="general", keyboard=None):
        digs_sent.append((text, keyboard))
        return True

    _messaging.push = _spy
    try:
        await digest.kurgan(VK, _dig({"title": "Мелкий курган", "resources": {"wood": 100},
                                      "silver": 3, "losses": {"melee": 2}}))
        await digest.kurgan(VK, _dig({"title": "Мелкий курган", "resources": {"wood": 50},
                                      "silver": 3, "losses": {}}))
    finally:
        _messaging.push = _real
    assert digs_sent == [], digs_sent
    digs = [r for r in await db.get_notifications(VK, 100)
            if r["text"].startswith("⛏ Курганы")]
    assert len(digs) == 1, [r["text"] for r in digs]
    assert "раскопано 2" in digs[0]["text"], digs[0]["text"]
    assert "дерево +150" in digs[0]["text"], digs[0]["text"]
    assert "серебро +6" in digs[0]["text"], digs[0]["text"]
    assert digest.should_digest({"artefact": "klyuch_ot_zamka"}) is False, \
        "артефакт — своя весть, не свёртка"
    assert digest.should_digest({"obereg": True}) is False, "оберег — своя весть"
    assert digest.should_digest({"resources": {"wood": 10}}) is True
    print("3. курганы свёрнуты, находка осталась своей вестью: OK")

    # 4. «Разобрать набеги» раскрывает каждый случай из летописи.
    for i in range(2):
        await db.add_history(VK, "raid", "🔥", "Набег ватаги на «Тестград» — {}".format(
            "отбит" if i == 0 else "разграблен"), "ватага 100 против обороны 150",
            full="🛡 Нападение отбито!\nНаша оборона: 150 · ватага: 100")
    screen = _Msg()
    await send_digest_details(screen, player, digest.RAID)
    body = "\n".join(screen.answers)
    assert "🛡 Набеги ватаги за день — 2" in body, body
    assert body.count("Набег ватаги на «Тестград»") == 2, body
    assert "Наша оборона: 150" in body, body
    assert "🏠 Главная" in screen.buttons[-1], screen.buttons[-1]
    print("4. раскрытие из летописи: 2 случая из 2: OK")

    # 5. Разовая весть не вливается в свёртку и не теряется рядом с ней.
    await db.add_notification(VK, "🏗 Стройка завершена: Амбары")
    rows = await db.get_notifications(VK)
    assert any("Стройка завершена" in r["text"] for r in rows), rows
    raid_row = next(r for r in rows if r["text"].startswith("🛡 Набеги"))
    assert "Стройка" not in raid_row["text"], raid_row["text"]
    news = _Msg()
    await send_notifications_menu(news, player)
    listing = news.answers[-1]
    assert listing.count("🛡 Набеги ватаги") == 2, listing
    assert "🏗 Стройка завершена" in listing, listing
    print("5. разовые вести рядом со свёрткой: OK")

    # 6. В чат свёртка идёт общим ключом частоты, а не своим: иначе у неё
    #    появился бы собственный лимит и чата стало бы больше, а не меньше.
    #    Курганы не идут в чат ни с каким ключом.
    from game import messaging
    sent = []
    spy_kb = []
    real_push = messaging.push

    async def _spy(vk_id, text, kind="general", keyboard=None):
        sent.append(kind)
        spy_kb.append(keyboard or "")
        return True

    messaging.push = _spy
    try:
        await digest.raid(VK, "Тестград", _raid(True))
        await digest.kurgan(VK, _dig({"resources": {"wood": 1}}))
    finally:
        messaging.push = real_push
    assert sent == ["general"], sent
    label = json.loads(spy_kb[-1])["buttons"][0][0]["action"]["label"]
    assert label == digest.RAID_PUSH, label
    print("6. в чат идут только набеги, общим лимитом: OK")

    # 7. Кнопки раскрытия доходят до летописи с любого экрана. «⛏ Разобрать
    #    курганы» начинается с того же значка, что и карточка кургана на карте,
    #    и раньше уходило в «Не понял, о каком кургане речь», а курганы в
    #    летописи лежат экспедицией — раскрытие искало пусто.
    import main as m

    for i in range(2):
        await db.add_history(VK, "expedition", "⛏", "Экспедиция «Мелкий курган»",
                             "добыча: дерево +{}".format(50 + i), full="⛏ Курган раскопан")
    # Старые подписи из уже отправленных вестей работают с любого экрана.
    for menu in ("kurgans", "notifications", ""):
        await db.set_menu(VK, menu)
        for command, head in (("⛏ Разобрать курганы", "⛏ Курганы за день"),
                              ("📜 Разобрать набеги", "🛡 Набеги ватаги за день")):
            press = _Msg(VK, command)
            await m.route_message(press)
            body = "\n".join(press.answers)
            assert "Не понял" not in body, (menu, command, body)
            assert "таких вестей нет" not in body, (menu, command, body)
            assert head in body, (menu, command, body)
    # Новые короткие кнопки — с экрана дел и из самих отчётов.
    for menu in ("tasks", "digest:kurgan"):
        await db.set_menu(VK, menu)
        for command, head in ((digest.KURGAN_BUTTON, "⛏ Курганы за день"),
                              (digest.RAID_BUTTON, "🛡 Набеги ватаги за день")):
            press = _Msg(VK, command)
            await m.route_message(press)
            body = "\n".join(press.answers)
            assert head in body, (menu, command, body)
    # А с карты и из меню «Курганы» — прежний раздел курганов, не отчёт.
    await db.set_menu(VK, "")
    press = _Msg(VK, digest.KURGAN_BUTTON)
    await m.route_message(press)
    assert "Курганы за день" not in "\n".join(press.answers), press.answers
    print("7. отчёты дня: старые и новые кнопки, раздел курганов на месте: OK")

    # 8. Отчёты дня — кнопками на экране «Текущие дела»: за сегодня есть что
    #    разобрать — есть кнопка, нет — пустой кнопки не держим.
    from screens.tasks import send_tasks_menu

    tasks = _Msg()
    await send_tasks_menu(tasks, player)
    kb = set(tasks.buttons[-1])
    # Отчёты — инлайн-кнопками на самом сообщении, и только они: основная
    # клавиатура от них не растёт.
    assert tasks.kb[-1].get("inline") is True, tasks.kb[-1]
    assert kb == {digest.KURGAN_BUTTON, digest.RAID_BUTTON}, kb
    text = tasks.answers[-1]
    assert text.splitlines()[1] == "Отчёты:", text
    other = 995002
    await db.create_player(other, "Новик", "polyane")
    quiet = dict(await db.get_player(other))
    tasks = _Msg()
    await send_tasks_menu(tasks, quiet)
    assert tasks.buttons[-1] == [] and tasks.kb[-1] == {}, tasks.buttons[-1]
    assert "Отчёты:" not in tasks.answers[-1], tasks.answers[-1]
    print("8. отчёты дня — инлайн-кнопками в «Текущих делах»: OK")

    # 9. Счёт отчётов на кнопке дел в главном меню: игрок видит, что есть что
    #    разобрать, не заходя на экран. Нет отчётов — кнопка без цифры, а сама
    #    команда с цифрой всё равно открывает экран.
    from screens.common import kb_main_for

    def tasks_labels(kb):
        return [b["action"]["label"] for row in kb["buttons"] for b in row]

    home = json.loads(await kb_main_for(player))
    assert "⏳ Текущие дела (2)" in tasks_labels(home), tasks_labels(home)
    assert len(home["buttons"]) == 5, "главная клавиатура должна остаться в 5 строк"
    quiet_home = json.loads(await kb_main_for(quiet))
    assert "⏳ Текущие дела" in tasks_labels(quiet_home), tasks_labels(quiet_home)
    await db.set_menu(VK, "main")
    press = _Msg(VK, "⏳ Текущие дела (2)")
    await m.route_message(press)
    body = "\n".join(press.answers)
    assert "Текущие дела" in body and "Не понял" not in body, body
    print("9. счёт отчётов на кнопке дел, команда с цифрой работает: OK")

    print("ТЕСТ «СВЁРТКА ВЕСТЕЙ ДНЯ» ПРОЙДЕН")


asyncio.run(main())
