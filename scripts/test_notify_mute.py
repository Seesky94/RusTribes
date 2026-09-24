# -*- coding: utf-8 -*-
"""Отказ VK «нельзя писать этому игроку» запоминается, а не повторяется вечно.

Игрок закрывает сообщения от бота — VK отвечает отказом на каждое донесение,
и свиперы стучались в закрытую дверь по десять раз в сутки: лог пух, вызовы
API тратились впустую. Теперь отказ запоминается на срок (config.NOTIFY_MUTE_HOURS),
и до его конца в чат этому игроку не пишем — но «Вести» заполняются по-прежнему,
чтобы важный исход (бой, захват владения) не потерялся.

Проверки, по шагам:

1. отказ VK (ошибка 901) не роняет отправку и ставит молчание;
2. пока молчим — в API не стучимся вовсе, а запись в «Вести» всё равно есть;
3. истёкший срок молчание не держит: следующее донесение снова уходит;
4. игрок написал сам — молчание снято, и бот пробует снова;
5. сетевой сбой молчанием не считается: это не отказ, а беда, её не запоминаем.
"""
import asyncio
import os
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import db  # noqa: E402
import main as m  # noqa: E402
from game import messaging  # noqa: E402


class VkRefusal(Exception):
    """Отказ VK с кодом: так отвечает vkbottle на закрытые сообщения."""

    def __init__(self, text, code=901):
        super().__init__(text)
        self.code = code


class VkTimeout(Exception):
    """Сетевой сбой: код к отправке отношения не имеет."""


class FakeApi:
    """Считает вызовы и умеет отказывать: то, что видит notify."""

    def __init__(self, error=None):
        self.error = error
        self.sent = []

        outer = self

        class Messages:
            @staticmethod
            async def send(**kwargs):
                if outer.error is not None:
                    raise outer.error
                outer.sent.append(kwargs)

        self.messages = Messages


async def notify(vk, text, kind):
    m._notification_last_sent.pop((int(vk), kind), None)
    return await m.notify(vk, text, kind=kind)


async def main() -> int:
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "notify_mute.db")
    await db.init_db()
    vk = 992401
    await db.create_player(vk, "Молчун", "polyane")

    api = FakeApi()
    old_api = m.bot.api
    # Свипер прогонов молчит в чате (`messaging.SILENT`): здесь проверяется
    # именно отправка, и VK поддельный — живому игроку ничего не грозит.
    silent = messaging.SILENT

    try:
        messaging.SILENT = False
        # Чистим кэши ИМЕННО те словари, что живут в game.messaging: присвоить
        # новый словарь в main — значит оставить модуль со старым кэшем.
        m._notification_last_sent.clear()
        m._notify_muted.clear()
        m.bot.api = api

        # 1. Отказ: молчание поставлено, игрок виден в базе.
        api.error = VkRefusal("Can't send messages for users without permission")
        ok = await notify(vk, "первое донесение", "battle")
        until = await db.get_notify_mute(vk)
        assert ok is True, "отказ не должен выглядеть как провал отправки"
        assert until > int(time.time()), "молчание не поставлено: {}".format(until)
        assert not api.sent, "сообщение ушло, хотя VK отказал"
        print("1. отказ VK запомнен на срок: OK")

        # 2. Молчим: в API не идём, но «Вести» пополняются.
        api.error = None
        before = len(await db.get_notifications(vk))
        assert await notify(vk, "второе донесение", "battle") is False, \
            "в молчании отправка считается сделанной"
        assert not api.sent, "в молчании всё-таки постучались в API"
        after = len(await db.get_notifications(vk))
        assert after > before, "донесение потерялось: в «Вестях» его нет"
        print("2. молчим в чат, но пишем в «Вести»: OK")

        # 3. Срок истёк — молчание не держит.
        await db.set_notify_mute(vk, int(time.time()) - 1, "просрочено")
        m._notify_muted.clear()
        assert await notify(vk, "третье донесение", "battle") is True, \
            "после срока отправка не возобновилась"
        assert len(api.sent) == 1, "после срока сообщение не ушло"
        print("3. истёкший срок отпускает молчание: OK")

        # 4. Игрок написал сам — молчание снимается.
        await db.set_notify_mute(vk, int(time.time()) + 3600, "свежий отказ")
        m._notify_muted.clear()
        assert await m.clear_notify_mute(vk) is True, "молчание не снялось"
        assert await db.get_notify_mute(vk) == 0, "в базе молчание осталось"
        assert await notify(vk, "четвёртое донесение", "battle") is True
        assert len(api.sent) == 2, "после письма игрока бот не попробовал снова"
        print("4. письмо игрока снимает молчание: OK")

        # 5. Сетевой сбой — не отказ: молчания не ставим.
        api.error = VkTimeout("истёк таймаут запроса")
        await notify(vk, "пятое донесение", "battle")
        assert await db.get_notify_mute(vk) == 0, "сетевой сбой записан как отказ"
        api.error = None
        assert await notify(vk, "шестое донесение", "battle") is True
        assert len(api.sent) == 3, "после сбоя сети бот не попробовал снова"
        print("5. сетевой сбой молчанием не считается: OK")

        # 6. Истёкшее молчание убирается свипером, а не копится.
        await db.set_notify_mute(vk, int(time.time()) - 10, "старое")
        removed = await db.purge_expired_notify_mutes(int(time.time()))
        assert removed >= 1 and await db.get_notify_mute(vk) == 0, \
            "истёкшее молчание осталось в таблице"
        print("6. свипер убирает истёкшее молчание: OK")
    finally:
        messaging.SILENT = silent
        m.bot.api = old_api
        m._notification_last_sent.clear()
        m._notify_muted.clear()

    print("Память об отказах уведомлений: проверки пройдены.")
    return 0


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass
    sys.exit(asyncio.run(main()))
