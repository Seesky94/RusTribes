import asyncio
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import db
import runtime


async def main():
    # Одиночный прогон (`python scripts/test_notifications.py`) — тоже прогон:
    # его строки не должны попадать в боевой bot.log к живым игрокам.
    if os.environ.get("MY_RPG_SILENT") != "0":
        assert runtime.SILENT, "тест пишет в боевой лог"
        assert runtime.LOG_PATH.name == "tests.log", runtime.LOG_PATH
    old_path = db.DB_PATH
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    db.DB_PATH = path
    try:
        await db.init_db()
        vk_id = 998877
        await db.add_notification(vk_id, "Первое событие")
        await db.add_notification(vk_id, "Второе событие")
        items = await db.get_notifications(vk_id)
        assert len(items) == 2
        assert await db.unread_notifications_count(vk_id) == 2
        await db.mark_notifications_read(vk_id)
        assert await db.unread_notifications_count(vk_id) == 0
        await db.clear_notifications(vk_id)
        assert await db.get_notifications(vk_id) == []
        print("notifications tests passed")
    finally:
        db.DB_PATH = old_path
        # Соединения переиспользуются и лежат в пуле — на Windows файл нельзя
        # удалить, пока его держит открытым хвост.
        await db.close_sessions()
        os.unlink(path)


asyncio.run(main())
