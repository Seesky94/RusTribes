"""Общие синглтоны проекта: логгер, клиент VK, пути и защита от дублей.

Вынесено из main.py, чтобы экраны, фоновые задачи и уведомления могли
делить bot/log без циклических импортов.
"""

import hashlib
import logging
import os
import sys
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
def _is_test_script() -> bool:
    """Запущен ли процесс как `scripts/test_*.py`.

    Раннер ставит `MY_RPG_SILENT=1` сам, но одиночный прогон
    (`python scripts/test_foo.py`) шёл мимо него и писал в боевой `bot.log`
    чужих игроков и тестовые отказы VK. Имя скрипта — единственный признак,
    который есть у любого теста, даже запущенного руками; `MY_RPG_SILENT=0`
    остаётся явным «пиши в боевой лог».
    """
    try:
        script = Path(sys.argv[0]).resolve()
    except (OSError, ValueError):
        return False
    return script.parent.name == "scripts" and script.name.startswith("test_")


SILENT = (os.environ.get("MY_RPG_SILENT") == "1"
          or (os.environ.get("MY_RPG_SILENT") != "0" and _is_test_script()))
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
# Слепок кода, с которым игра поднялась: JSON «путь: sha1». Его пишет сама игра на
# старте (`main.main`), а сторож сравнивает с текущим — по содержимому, а не по
# времени файла: `git checkout` и `touch` меняют время, не меняя ни одного знака,
# и перезапускать из-за них игру незачем.
BOT_CODE_PATH = Path("logs/bot.code")
# Что игра читает при старте: свои модули в корне и пакеты `game/` и `screens/`.
# Скрипты и тесты в `scripts/` игра не импортирует вовсе — их правка игру старыми
# не делает, и перезапускать её из-за сторожа, который сам себя починил, незачем.
ROOT = Path(__file__).resolve().parent
CODE_DIRS = ("game", "screens")
WATCHDOG_PID_PATH = OPS_DIR / "watchdog.pid"
WATCHDOG_HEARTBEAT_PATH = OPS_DIR / "watchdog.heartbeat"
WATCHDOG_LOG_PATH = OPS_DIR / "watchdog.log"
# Флаг остановки: сторож ставит его, когда расписание закрыло окно, а игра читает
# и сворачивается сама (`stop_watcher` в main.py).
BOT_STOP_FLAG = OPS_DIR / "bot.stop"
# Флаг «идёт работа»: сторож его видит и не трогает игру — ни поднять, ни починить.
# Нужен, когда мы правим что-то серьёзное и подъём посреди миграции был бы некстати.
BOT_HOLD_FLAG = OPS_DIR / "bot.hold"
# Флаг «хозяин дома»: сторож уходит, даже когда часы ещё в рабочем окне. Окно по
# расписанию — это «хозяин на работе», а вернулся он с работы или ушёл пораньше,
# и по часам это не узнать. Пока флаг стоит, страховка делает ровно то же, что вне
# окна: лежащую игру поднимает, живую не трогает ничем.
BOT_HOME_FLAG = OPS_DIR / "bot.home"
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


# --- Счётчик сбоев опроса ВК ---
#
# Зачем он. Симптом жил только в `logs/console.log`: VKBottle ловит обрыв
# лонг-полла сам, пишет «Unable to make request to BotPolling, retrying...» и
# молча переподключается — до `poll_loop` в main.py ошибка не доходит, тот её
# не видит и не пишет. Пулс (`groups.getLongPollServer`) тоже не помогает: он
# ходит на api.vk.com, а поллинг — на lp.vk.com, и один может лежать, а другой
# отвечать. За два дня набралось 39 таких строк, и в bot.log не было ни одной.
#
# Ловить больше нечего: единственное место, где сбой виден, — запись в логере
# vkbottle. Считаем их подряд и говорим в bot.log, когда это уже не «домашка
# моргнула», и когда связь вернулась.
VK_POLL_FAIL_MARK = "Unable to make request"
VK_POLL_FAIL_WARN = 5        # столько подряд — уже не моргнуло, а сбой связи
VK_POLL_FAIL_REMIND = 100    # дальше напоминаем раз в столько же, а не на каждый
VK_POLL_RECOVER_SEC = 300    # столько тишины после сбоя — считаем связь живой


class _VkPollFailureCounter(logging.Handler):
    """Считает сбои опроса ВК подряд и пишет о них в bot.log.

    Отдельный обработчик, а не правка чужого кода: логгер vkbottle — чужой,
    и ловить его записи честнее, чем подменять методы библиотеки.
    """

    def __init__(self):
        super().__init__(level=logging.WARNING)
        self.streak = 0        # сбоев подряд
        self._first_at = 0.0   # когда началась текущая серия
        self._last_at = 0.0    # когда был последний сбой

    def emit(self, record):
        # Обработчик не имеет права ронять поллинг: любая ошибка здесь
        # съедается молча, как и любая ошибка в счётчике.
        try:
            self._account(record)
        except Exception:
            pass

    def _account(self, record):
        message = record.getMessage()
        if VK_POLL_FAIL_MARK not in message:
            return
        now = time.time()
        if self.streak and now - self._last_at > VK_POLL_RECOVER_SEC:
            # Серия прервалась тишиной: связи как будто и не было.
            log.info("опрос ВК: связь вернулась (сбоев подряд было %d)", self.streak)
            self.streak = 0
        if not self.streak:
            self._first_at = now
        self.streak += 1
        self._last_at = now
        if self.streak == VK_POLL_FAIL_WARN:
            log.warning("опрос ВК: сбоев подряд %d (%.0f с) — %s",
                        self.streak, now - self._first_at, message)
        elif self.streak > VK_POLL_FAIL_WARN and self.streak % VK_POLL_FAIL_REMIND == 0:
            log.warning("опрос ВК: сбоев подряд уже %d за %.1f мин — %s",
                        self.streak, (now - self._first_at) / 60, message)


_vk_poll_failures = _VkPollFailureCounter()


def install_vk_poll_counter() -> _VkPollFailureCounter:
    """Включить счётчик сбоев опроса ВК. Зовется один раз, на старте игры."""
    vk_logger = logging.getLogger("vkbottle")
    if _vk_poll_failures not in vk_logger.handlers:
        vk_logger.addHandler(_vk_poll_failures)
    return _vk_poll_failures


def vk_poll_failures() -> int:
    """Сколько сбоев опроса ВК шло подряд на момент вопроса (0 — связи нет)."""
    return _vk_poll_failures.streak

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


def code_files(root=None):
    """Модули, которые игра читает при старте: корень проекта, `game/`, `screens/`."""
    base = Path(root) if root is not None else ROOT
    yield from sorted(base.glob("*.py"))
    for sub in CODE_DIRS:
        yield from sorted((base / sub).rglob("*.py"))


def code_fingerprint(root=None):
    """Слепок кода: `{"game/battle.py": sha1}` — сравнивать по содержимому."""
    base = Path(root) if root is not None else ROOT
    out = {}
    for path in code_files(base):
        try:
            data = path.read_bytes()
        except OSError:
            continue
        key = str(path.relative_to(base)).replace("\\", "/")
        out[key] = hashlib.sha1(data).hexdigest()
    return out


def write_code_stamp(path=BOT_CODE_PATH, root=None):
    """Записать слепок кода на старте игры: ровно то, что уйдёт в память."""
    import json
    stamp = code_fingerprint(root)
    try:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(stamp, ensure_ascii=False, sort_keys=True),
                        encoding="utf-8")
    except OSError:
        pass      # слепок — удобство сторожа, а не условие старта игры
    return stamp


def read_code_stamp(path=BOT_CODE_PATH):
    """Слепок со старта игры; None — его нет или он битый (игра старше 20.10)."""
    import json
    try:
        stamp = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return stamp if isinstance(stamp, dict) else None


def remember_event(event_id, oldest=0):
    if event_id in _processed_event_ids:
        return False
    _processed_event_ids.add(event_id)
    if len(_processed_event_ids) > _MAX_PROCESSED:
        _processed_event_ids.discard(next(iter(_processed_event_ids)))
    return True