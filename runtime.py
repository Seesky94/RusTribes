"""Общие синглтоны проекта: логгер, клиент VK, пути и защита от дублей.

Вынесено из main.py, чтобы экраны, фоновые задачи и уведомления могли
делить bot/log без циклических импортов.
"""

import logging
import os
import time
from logging.handlers import RotatingFileHandler
from pathlib import Path

from dotenv import load_dotenv
from vkbottle import Bot

load_dotenv()
os.makedirs("logs", exist_ok=True)

# Версия бота и момент старта (для «Технического»).
VERSION = "0.10.0"
STARTED_AT = time.time()
# Ротация лога: 5 МБ × 3 файла — чтобы logs/bot.log не рос бесконечно на сервере.
_handler = RotatingFileHandler("logs/bot.log", maxBytes=5 * 1024 * 1024,
                               backupCount=3, encoding="utf-8")
_handler.setFormatter(logging.Formatter(
    "%(asctime)s %(levelname)s %(name)s: %(message)s"))
_root = logging.getLogger()
if not _root.handlers:
    _root.addHandler(_handler)
log = logging.getLogger("game")
log.setLevel(logging.INFO)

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