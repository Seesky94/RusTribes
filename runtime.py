"""Общие синглтоны проекта: логгер, клиент VK, пути и защита от дублей.

Вынесено из main.py, чтобы экраны, фоновые задачи и уведомления могли
делить bot/log без циклических импортов.
"""

import logging
import os
from pathlib import Path

from dotenv import load_dotenv
from vkbottle import Bot

load_dotenv()
os.makedirs("logs", exist_ok=True)
logging.basicConfig(filename="logs/bot.log", level=logging.INFO,
                    format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("game")

TOKEN = os.getenv("VK_TOKEN")
GROUP_ID = int(os.getenv("VK_GROUP_ID", "0"))
bot = Bot(token=TOKEN) if TOKEN else None

INSTANCE_LOCK_PATH = Path("logs/my_rpg.lock")
BOT_PID_PATH = Path("logs/bot.pid")

_processed_event_ids = set()
_MAX_PROCESSED = 500


def remember_event(event_id, oldest=0):
    if event_id in _processed_event_ids:
        return False
    _processed_event_ids.add(event_id)
    if len(_processed_event_ids) > _MAX_PROCESSED:
        _processed_event_ids.discard(next(iter(_processed_event_ids)))
    return True