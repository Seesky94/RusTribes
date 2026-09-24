# -*- coding: utf-8-
import asyncio, os, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import db
import main as m
import config
from game import messaging

async def main():
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), 'notify.db')
    await db.init_db()
    vk = 991201
    await db.create_player(vk, 'Test', 'polyane')
    sent = []
    class Api:
        class messages:
            @staticmethod
            async def send(**kwargs): sent.append(kwargs)
    old = m.bot.api
    m.bot.api = Api()
    # Свипер прогонов молчит в чате (`messaging.SILENT`): проверяется отправка,
    # и VK поддельный — живому игроку ничего не грозит.
    silent = messaging.SILENT
    messaging.SILENT = False
    try:
        m._notification_last_sent.clear()
        assert await m.notify(vk, 'one', kind='scout') is True
        assert await m.notify(vk, 'duplicate', kind='scout') is False
        assert await m.notify(vk, 'other', kind='raid') is True
        assert len(sent) == 2
        m._notification_last_sent[(vk, 'scout')] -= config.NOTIFY_MIN_INTERVAL_SEC
        assert await m.notify(vk, 'after pause', kind='scout') is True
        assert len(sent) == 3
    finally:
        messaging.SILENT = silent
        m.bot.api = old
    print('notify rate limit: OK')

asyncio.run(main())
