# -*- coding: utf-8 -*-
"""Экран «🏞 Владения» листается страницами, а не бьётся на сообщения.

Раньше список владений рос вместе с делами игрока и уезжал несколькими
сообщениями подряд (защита от лимита ВК в 4096 знаков). Теперь он разбит на
страницы с кнопками «◀ Владения 2/6» / «Владения 4/6 ▶»: одна команда — одно
сообщение, кнопка несёт номер страницы в подписи и открывает его точно.

Проверяется делом: сколько владений показано на странице, одна ли весть на
команду, ходят ли кнопки вперёд и назад, не ломается ли край страницы и
видит ли игрок свою вотчину на любой из страниц.
"""
import asyncio
import os
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import db
import main as m
from screens.estates import ESTATES_PER_PAGE, resolve_estates_page
from screens.commands import norm

LIMIT = 4000


class Msg:
    def __init__(self, vk_id, text=""):
        self.from_id = str(vk_id)
        self.text = text
        self.answers = []
        self.keyboard = None

    async def answer(self, text, **kwargs):
        self.answers.append(text)
        if kwargs.get("keyboard") is not None:
            self.keyboard = kwargs["keyboard"]


async def send(vk, text):
    msg = Msg(vk, text)
    await m.route_message(msg)
    return msg, " ".join(msg.answers)


def page_buttons(keyboard):
    """Подписи кнопок листания из клавиатуры сообщения."""
    if not keyboard:
        return []
    import json
    kb = keyboard if isinstance(keyboard, dict) else json.loads(keyboard)
    labels = [b["action"].get("label", "") for row in kb.get("buttons", [])
              for b in row if b.get("action", {}).get("type") == "text"]
    return [l for l in labels if resolve_estates_page(norm(l)) is not None]


async def main() -> int:
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_estates_paging.db")
    await db.init_db()
    vk = 998771
    await db.create_player(vk, "Вотчинник", "polyane")
    await db.set_coords(vk, 50, 50)

    # Готовим столько владений, чтобы влезло две полные страницы и остаток
    # — так видно и границы листов, и последний.
    total = ESTATES_PER_PAGE * 2 + 3
    now = int(time.time())
    for i in range(total):
        await db.add_estate(vk, "pastbische", 1, x=60 + i, y=70,
                            expires_at=now + 3600 * (i + 2))

    # 1. Одна команда — одна весть, а не пачка (прочие ответы того же хода —
    #    награды и знамёна из тика, к экрану владений они не относятся).
    msg, out = await send(vk, "🏞 Владения")
    screens = [a for a in msg.answers if "Внешние владения" in a]
    assert len(screens) == 1, msg.answers
    assert len(screens[0]) < LIMIT, len(screens[0])
    print("1. Экран владений — одно сообщение, {} знаков: OK".format(len(screens[0])))

    # 2. Первая страница: не больше вместимости и счётчик страниц на месте.
    assert "Страница 1 из 3" in out, out
    shown = [i for i in range(1, total + 1) if "\n{}. ".format(i) in out]
    assert shown == list(range(1, ESTATES_PER_PAGE + 1)), shown
    print("2. Страница 1 из 3, владений {} из {}: OK".format(len(shown), total))

    # 3. На первой странице нет кнопки «назад», есть «дальше» — и она ведёт
    #    ровно на вторую страницу.
    btns = page_buttons(msg.keyboard)
    assert len(btns) == 1, btns
    assert resolve_estates_page(norm(btns[0])) == 2, btns
    _, out2 = await send(vk, btns[0])
    assert "Страница 2 из 3" in out2, out2
    shown2 = [i for i in range(1, total + 1) if "\n{}. ".format(i) in out2]
    assert shown2 == list(range(ESTATES_PER_PAGE + 1, ESTATES_PER_PAGE * 2 + 1)), shown2
    print("3. «{}» открывает страницу 2 с владениями {}…: OK".format(
        btns[0], shown2[0]))

    # 4. Со второй страницы обе кнопки: назад — на первую, вперёд — на третью.
    return await _edges(vk, total)


async def _edges(vk, total) -> int:
    msg = Msg(vk, "Владения 2/3 ▶")
    await m.route_message(msg)
    out2 = msg.answers[-1]
    assert len(msg.answers) == 1, msg.answers
    assert "Страница 2 из 3" in out2, out2
    btns = page_buttons(msg.keyboard)
    assert len(btns) == 2, btns
    back = next(b for b in btns if resolve_estates_page(norm(b)) == 1)
    fwd = next(b for b in btns if resolve_estates_page(norm(b)) == 3)

    _, out1 = await send(vk, back)
    assert "Страница 1 из 3" in out1, out1
    _, out3 = await send(vk, fwd)
    assert "Страница 3 из 3" in out3, out3
    print("4. «{}» и «{}» листают туда и обратно: OK".format(back, fwd))

    # 5. Последняя страница: остаток списка, вперёд идти некуда.
    assert out3.count("Пастбище") == 3, out3
    last = [i for i in range(1, total + 1) if "\n{}. ".format(i) in out3]
    assert last == list(range(ESTATES_PER_PAGE * 2 + 1, total + 1)), last
    msg3 = Msg(vk, "Владения 3/3 ▶")
    await m.route_message(msg3)
    tail_btns = page_buttons(msg3.keyboard)
    assert len(tail_btns) == 1, tail_btns
    assert resolve_estates_page(norm(tail_btns[0])) == 2, tail_btns
    print("5. Последняя страница — владения {}…, вперёд нет: OK".format(last[0]))

    # 6. Номер страницы за краем не роняет экран: открывается крайняя.
    _, out_hi = await send(vk, "Владения 99/3 ▶")
    assert "Страница 3 из 3" in out_hi, out_hi
    _, out_lo = await send(vk, "◀ Владения 0/3")
    assert "Страница 1 из 3" in out_lo, out_lo
    print("6. Страница за краем (99 и 0) — открывается крайняя: OK")

    # 7. Ни одно владение не потерялось между страницами.
    seen = []
    for p in range(1, 4):
        _, text = await send(vk, "Владения {}/3 ▶".format(p))
        seen.extend(i for i in range(1, total + 1) if "\n{}. ".format(i) in text)
    assert sorted(seen) == list(range(1, total + 1)), seen
    print("7. Все {} владений видны по страницам ровно по разу: OK".format(total))

    # 8. Короткий список места не делит: одна страница и обычная клавиатура.
    vk2 = 998772
    await db.create_player(vk2, "Односелец", "polyane")
    await db.set_coords(vk2, 80, 80)
    await db.add_estate(vk2, "pastbische", 1, x=90, y=90, expires_at=int(time.time()) + 3600)
    msg_s, out_s = await send(vk2, "владения")
    screens_s = [a for a in msg_s.answers if "Внешние владения" in a]
    assert len(screens_s) == 1, msg_s.answers
    out_s = screens_s[0]
    assert "Страница" not in out_s, out_s
    assert page_buttons(msg_s.keyboard) == [], msg_s.keyboard
    print("8. Одно владение — без страниц и без кнопок листания: OK")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
