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
OPS_DIR = Path("logs/ops")

# Версия бота и момент старта (для «Технического»).
VERSION = "0.10.0"
STARTED_AT = time.time()

# Флаг «это прогон, а не игра»: его ставит раннер тестов (`scripts/run_all_tests.py`),
# и на нём висят две вещи — молчание вестей в VK (`game.messaging`) и свой лог.
# Боевой `logs/bot.log` — про живую игру: в нём и вести игроков, и судьбы мира.
# Строки прогонов (чужие игроки, волны орды на копии базы, найм 99xxx) читаются
# там как события мира, а сам лог от них растёт — да и пару «двух волн орды»
# видно было только из-за них. Прогоны и разборы пишут в `logs/ops/tests.log`,
# а уборщик (`game/janitor`) уносит его по общему сроку разовых выгрузок.
SILENT = os.environ.get("MY_RPG_SILENT") == "1"
if SILENT:
    OPS_DIR.mkdir(parents=True, exist_ok=True)
LOG_PATH = OPS_DIR / "tests.log" if SILENT else Path("logs/bot.log")
# Ротация лога: 5 МБ × 3 файла — чтобы logs/bot.log не рос бесконечно на сервере.
_handler = RotatingFileHandler(str(LOG_PATH), maxBytes=5 * 1024 * 1024,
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

# Игра и её сторож держат состояние врозь, чтобы перезапуск одного не путал другого.
# В `logs/` пишет сама игра: лог (`bot.log`), консоль (`console.log`), PID и два
# пульса. В `logs/ops/` живёт всё про сторожа и расписание: его PID, пульс, лог и
# два флага, через которые он говорит с игрой.
INSTANCE_LOCK_PATH = Path("logs/my_rpg.lock")
BOT_PID_PATH = Path("logs/bot.pid")
BOT_HEARTBEAT_PATH = Path("logs/bot.heartbeat")
BOT_VK_PATH = Path("logs/bot.vk")
WATCHDOG_PID_PATH = OPS_DIR / "watchdog.pid"
WATCHDOG_HEARTBEAT_PATH = OPS_DIR / "watchdog.heartbeat"
WATCHDOG_LOG_PATH = OPS_DIR / "watchdog.log"
# Флаг остановки: сторож ставит его, когда расписание закрыло окно, а игра читает
# и сворачивается сама (`stop_watcher` в main.py).
BOT_STOP_FLAG = OPS_DIR / "bot.stop"
# Флаг «идёт работа»: сторож его видит и не трогает игру — ни поднять, ни починить.
# Нужен, когда мы правим что-то серьёзное и подъём посреди миграции был бы некстати.
BOT_HOLD_FLAG = OPS_DIR / "bot.hold"
# След пусков заданий Windows (`--trace`): одна строка на пуск — сработало ли задание
# и что оно сделало. Без него тихий пуск (нечего было чинить) не отличить от
# неслучившегося, а разница велика: одно — забота, другое — сломанная страховка.
TASK_TRACE_PATH = OPS_DIR / "task_runs.log"
# Вывод самого задания Windows (`task_*.bat` перенаправляет туда stdout и stderr).
# У `pythonw` консоли нет: без этого файла падение проверки не видно вообще —
# задание молча возвращает код ошибки, и разбирать нечего (так и вышло: задания от
# SYSTEM падали с кодом 1 пять суток, а причина нигде не записывалась).
TASK_OUT_PATH = OPS_DIR / "task_out.log"


def stop_requested() -> bool:
    """Сторож просит игру остановиться прямо сейчас?"""
    return BOT_STOP_FLAG.exists()

_processed_event_ids = set()
_MAX_PROCESSED = 500


def check_project_modules(packages=("game", "screens")):
    """Импортирует все модули проекта на старте и называет сломанные.

    Зачем это на старте. Часть модулей бот подтягивает лениво: `game.battle`
    приходит в `screens.profile` через `city_attack` только когда игрок откроет
    «Город». Ошибка в таком модуле не мешает боту запуститься — он поднимается и
    отвечает на команды, а игрок получает «⚠ Не удалось выполнить команду» на
    части кнопок, и в логе остаётся один ImportError. Один прогон импортов на
    старте называет сломанный модуль сразу в логе, до того как это увидит игрок.

    Возвращает список (модуль, ошибка) — тест может проверить, что он пуст.
    """
    import importlib
    import pkgutil

    broken = []
    total = 0
    for name in packages:
        try:
            package = importlib.import_module(name)
        except Exception as exc:
            broken.append((name, "{}: {}".format(type(exc).__name__, exc)))
            continue
        for info in pkgutil.iter_modules(package.__path__):
            module = "{}.{}".format(name, info.name)
            total += 1
            try:
                importlib.import_module(module)
            except Exception as exc:
                broken.append((module, "{}: {}".format(type(exc).__name__, exc)))
    for module, error in broken:
        log.error("стартовая проверка: модуль %s не импортируется — %s", module, error)
    if broken:
        log.error(
            "стартовая проверка: сломано модулей %d из %d — экраны, что их зовут, "
            "ответят игроку «не удалось выполнить команду»", len(broken), total)
    else:
        log.info("стартовая проверка: все %d модулей импортируются чисто", total)
    return broken


def remember_event(event_id, oldest=0):
    if event_id in _processed_event_ids:
        return False
    _processed_event_ids.add(event_id)
    if len(_processed_event_ids) > _MAX_PROCESSED:
        _processed_event_ids.discard(next(iter(_processed_event_ids)))
    return True