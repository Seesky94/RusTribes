import asyncio
import json
import logging
import os
import random
import re
import time
from pathlib import Path

import aiohttp
import aiosqlite
from dotenv import load_dotenv
from vkbottle import Bot, Keyboard, KeyboardButtonColor, Text
from vkbottle.bot import Message

import db
import config
from game import tick
from game.buildings import (
    BUILDING_BY_CODE, BUILDINGS, BUILDING_BY_TITLE,
    build_time_sec, cost_for, prod_for, storage_cap,
    CATEGORIES, buildings_by_category,
    PATROL_RADII, patrol_radius, extra_bonus_text, train_bonus,
    spy_speed_mult, antispy_catch_chance,
)
from game.nations import NATIONS, START_RESOURCES
from game.sciences import SCIENCES, SCIENCE_BY_CODE
from game.units import UNIT_BY_CODE, UNITS, unit_cost
from game.artefacts import artefact_bonuses
from game import worldmap

load_dotenv()
os.makedirs("logs", exist_ok=True)
logging.basicConfig(filename="logs/bot.log", level=logging.INFO,
                    format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("game")
INSTANCE_LOCK_PATH = Path("logs/my_rpg.lock")
BOT_PID_PATH = Path("logs/bot.pid")


def _pid_alive(pid: int) -> bool:
    """Жив ли процесс с данным PID (кросс-платформенно)."""
    if os.name == "nt":
        import ctypes
        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        h = ctypes.windll.kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not h:
            return False
        ctypes.windll.kernel32.CloseHandle(h)
        return True
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def acquire_instance_lock():
    """Блокирует запуск второй копии; сам лечит битые замки после жёсткого kill."""
    INSTANCE_LOCK_PATH.parent.mkdir(parents=True, exist_ok=True)
    for _ in range(2):
        try:
            fd = os.open(str(INSTANCE_LOCK_PATH), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.write(fd, str(os.getpid()).encode("ascii"))
            os.close(fd)
            return
        except FileExistsError:
            pass
        try:
            old_pid = int(INSTANCE_LOCK_PATH.read_text(encoding="ascii").strip())
        except (OSError, ValueError):
            old_pid = None
        if old_pid and old_pid != os.getpid() and _pid_alive(old_pid):
            log.warning("Another instance running (PID %s).", old_pid)
            raise SystemExit(1)
        log.warning("Removing stale instance lock (PID %s).", old_pid)
        try:
            INSTANCE_LOCK_PATH.unlink(missing_ok=True)
        except OSError:
            raise SystemExit(1)
    raise SystemExit(1)


def release_instance_lock():
    try:
        INSTANCE_LOCK_PATH.unlink(missing_ok=True)
    except OSError:
        pass


_processed_event_ids = set()
_notification_last_sent = {}
_MAX_PROCESSED = 500


def remember_event(event_id, oldest=0):
    if event_id in _processed_event_ids:
        return False
    _processed_event_ids.add(event_id)
    if len(_processed_event_ids) > _MAX_PROCESSED:
        _processed_event_ids.discard(next(iter(_processed_event_ids)))
    return True


# --- Keyboards ---
EMOJI = {"gold": "\U0001f4b0", "wood": "\U0001fab5", "grain": "\U0001f33e",
         "stone": "\U0001faa8", "iron": "\u26cf", "silver": "\u26aa"}


def kb_main():
    return (Keyboard()
        .add(Text("🏗 Строительство"))
        .add(Text("🏞 Владения")).row()
        .add(Text("⚔ Армия"))
        .add(Text("🗺 Карта")).row()
        .add(Text("📜 Исследования"))
        .add(Text("🛒 Рынок")).row()
        .add(Text("📋 Меню"))
        .add(Text("🏰 Город")).row()
        .add(Text("⏳ Текущие дела")).get_json())


def kb_menu():
    return (Keyboard()
        .add(Text("\u2139 \u0418\u043d\u0444\u043e")).add(Text("\u2699 \u041d\u0430\u0441\u0442\u0440\u043e\u0439\u043a\u0438")).row()
        .add(Text("\U0001f3c6 \u0421\u043f\u0438\u0441\u043a\u0438")).add(Text("\U0001f4dc \u0421\u0432\u0438\u0442\u043a\u0438")).row()
        .add(Text("\U0001f91d \u0411\u0440\u0430\u0442\u0447\u0438\u043d\u0430")).add(Text("\U0001f4dc \u0412\u0435\u0441\u0442\u0438")).row()
        .add(Text("\U0001f3c5 \u0414\u043e\u0441\u0442\u0438\u0436\u0435\u043d\u0438\u044f")).row()
        .add(Text("\u041d\u0430\u0437\u0430\u0434")).get_json())


def kb_map_nav():
    return (Keyboard()
        .add(Text("\u2b05 \u0432\u043b\u0435\u0432\u043e")).add(Text("\u2b06 \u0432\u0432\u0435\u0440\u0445")).add(Text("\u27a1 \u0432\u043f\u0440\u0430\u0432\u043e")).row()
        .add(Text("\u2b07 \u0432\u043d\u0438\u0437")).add(Text("\U0001f3e0 \u0434\u043e\u043c\u043e\u0439")).row()
        .add(Text("\U0001f50d \u0418\u0441\u0441\u043b\u0435\u0434\u043e\u0432\u0430\u0442\u044c")).add(Text("\u26cf \u041a\u0443\u0440\u0433\u0430\u043d\u044b")).row()
        .add(Text("\u041d\u0430\u0437\u0430\u0434")).get_json())


def kb_settings():
    return (Keyboard().row().add(Text("\u270f \u041f\u0435\u0440\u0435\u0438\u043c\u0435\u043d\u043e\u0432\u0430\u0442\u044c \u0433\u043e\u0440\u043e\u0434")).row()
        .add(Text("\U0001f4cd \u041f\u0435\u0440\u0435\u043d\u0435\u0441\u0442\u0438 \u0433\u043e\u0440\u043e\u0434 \u2014 15 \u0441\u0435\u0440\u0435\u0431\u0440\u0430")).row()
        .add(Text("\U0001f4a5 \u041d\u0430\u0447\u0430\u0442\u044c \u0437\u0430\u043d\u043e\u0432\u043e")).row()
        .add(Text("\u041d\u0430\u0437\u0430\u0434")).get_json())


def kb_numbers(count):
    kb = Keyboard()
    for i in range(1, count + 1):
        if (i - 1) % 3 == 0:
            kb.row()
        kb.add(Text(str(i)))
    kb.row().add(Text("\u041d\u0430\u0437\u0430\u0434"))
    return kb.get_json()


def kb_army(has_troops):
    """Клавиатура экрана Армии: цифры для найма + кнопки роспуска под родами."""
    kb = Keyboard()
    for i in range(1, len(UNITS) + 1):
        if (i - 1) % 4 == 0:
            kb.row()
        kb.add(Text(str(i)))
    for idx, code in enumerate(has_troops):
        if idx % 2 == 0:
            kb.row()
        kb.add(Text("💸 Распустить {}".format(UNIT_BY_CODE[code].title.lower())))
    kb.row().add(Text("Назад"))
    return kb.get_json()


def kb_dismiss():
    return (Keyboard().row()
        .add(Text("все"))
        .add(Text("Назад")).get_json())


def kb_hire():
    return (Keyboard().row()
        .add(Text("\u041d\u0430\u043d\u044f\u0442\u044c 1"))
        .add(Text("\u041d\u0430\u043d\u044f\u0442\u044c 5"))
        .add(Text("\u041d\u0430\u043d\u044f\u0442\u044c 10")).row()
        .add(Text("\u041d\u0430\u0437\u0430\u0434")).get_json())

# --- Utilities ---

def _btn_key(text):
    """Канонический ключ кнопки: без вариативных символов (VK присылает эмодзи
    в разной форме: ✍️/✍, ✉️/✉), нижний регистр, один пробел."""
    t = (text or "").strip().lower()
    t = re.sub(r"[\ufe0f\u200b\u200c\u200d\x1b\x00]", "", t)
    return re.sub(r"\s+", " ", t).rstrip()


MENU_ALIASES = {_btn_key(k): v for k, v in {
    "\U0001f3d7 \u0441\u0442\u0440\u043e\u0438\u0442\u0435\u043b\u044c\u0441\u0442\u0432\u043e": "\u0441\u0442\u0440\u043e\u0438\u0442\u0435\u043b\u044c\u0441\u0442\u0432\u043e",
    "\U0001f3df \u0432\u043b\u0430\u0434\u0435\u043d\u0438\u044f": "\u0432\u043b\u0430\u0434\u0435\u043d\u0438\u044f", "\U0001f3de \u0432\u043b\u0430\u0434\u0435\u043d\u0438\u044f": "\u0432\u043b\u0430\u0434\u0435\u043d\u0438\u044f",
    "\u2694 \u0430\u0440\u043c\u0438\u044f": "\u0430\u0440\u043c\u0438\u044f",
    "\U0001f5fa \u043a\u0430\u0440\u0442\u0430": "\u043a\u0430\u0440\u0442\u0430",
    "\U0001f4dc \u0438\u0441\u0441\u043b\u0435\u0434\u043e\u0432\u0430\u043d\u0438\u044f": "\u0438\u0441\u0441\u043b\u0435\u0434\u043e\u0432\u0430\u043d\u0438\u044f",
    "\U0001f4cb \u043c\u0435\u043d\u044e": "\u043c\u0435\u043d\u044e",
    "\U0001f3c6 \u0441\u043f\u0438\u0441\u043a\u0438": "\u0441\u043f\u0438\u0441\u043a\u0438", "🏆 списки": "списки",
    "\U0001f91d \u0431\u0440\u0430\u0442\u0447\u0438\u043d\u0430": "\u0431\u0440\u0430\u0442\u0447\u0438\u043d\u0430", "🤝 братчина": "братчина",
    "\u2139 \u0438\u043d\u0444\u043e": "\u0438\u043d\u0444\u043e",
    "\u2699 \u043d\u0430\u0441\u0442\u0440\u043e\u0439\u043a\u0438": "\u043d\u0430\u0441\u0442\u0440\u043e\u0439\u043a\u0438",
    "\U0001f6d2 \u0440\u044b\u043d\u043e\u043a": "\u0440\u044b\u043d\u043e\u043a",
    "\U0001f4dc \u0441\u0432\u0438\u0442\u043a\u0438": "\u0441\u0432\u0438\u0442\u043a\u0438", "📜 свитки": "свитки",
    "\U0001f3e0 \u0434\u043e\u043c\u043e\u0439": "\u0434\u043e\u043c\u043e\u0439",
    "\U0001f4dc \u0432\u0435\u0441\u0442\u0438": "\u0432\u0435\u0441\u0442\u0438",
    "\u23f3 \u0442\u0435\u043a\u0443\u0449\u0438\u0435 \u0434\u0435\u043b\u0430": "\u0442\u0435\u043a\u0443\u0449\u0438\u0435 \u0434\u0435\u043b\u0430",
    "\U0001f50d \u0438\u0441\u0441\u043b\u0435\u0434\u043e\u0432\u0430\u0442\u044c": "\u0438\u0441\u0441\u043b\u0435\u0434\u043e\u0432\u0430\u0442\u044c",
    "\U0001f3c5 \u0434\u043e\u0441\u0442\u0438\u0436\u0435\u043d\u0438\u044f": "\u0434\u043e\u0441\u0442\u0438\u0436\u0435\u043d\u0438\u044f",
    "\u043d\u0430\u0437\u0430\u0434": "\u043d\u0430\u0437\u0430\u0434", "\u21a9 \u043d\u0430\u0437\u0430\u0434": "\u043d\u0430\u0437\u0430\u0434", "\u2b05 \u043d\u0430\u0437\u0430\u0434": "\u043d\u0430\u0437\u0430\u0434",
    "\U0001f3e0 \u0433\u043b\u0430\u0432\u043d\u0430\u044f": "\u0433\u043b\u0430\u0432\u043d\u0430\u044f",
    "\u2b06 \u0432\u0432\u0435\u0440\u0445": "\u0432\u0432\u0435\u0440\u0445", "\u27a1 \u0432\u043f\u0440\u0430\u0432\u043e": "\u0432\u043f\u0440\u0430\u0432\u043e",
    "\u2b07 \u0432\u043d\u0438\u0437": "\u0432\u043d\u0438\u0437", "\u2b05 \u0432\u043b\u0435\u0432\u043e": "\u0432\u043b\u0435\u0432\u043e",
    "\u26cf \u043a\u0443\u0440\u0433\u0430\u043d\u044b": "\u043a\u0443\u0440\u0433\u0430\u043d\u044b", "🏞 владения": "владения",
    "💰 казна": "братчина казна", "📦 взнос": "братчина взнос",
    "👥 участники": "братчина участники", "✉️ пригласить": "братчина пригласить",
    "🛡 назначить": "братчина назначить", "🚫 исключить": "братчина исключить",
    "💥 распустить": "братчина распустить", "🚪 выйти": "братчина выйти",
    "⚔ ратный сбор": "братчина сбор", "✍️ создать братчину": "братчина создать",
    "⚔ вступить войском": "сбор в бой", "⚔ создать сбор": "сбор создать",
    "🚫 отменить сбор": "сбор отмена",
    "📜 история": "братчина история",
    "🧹 починить членства": "братчина починить членства",
    "починить членства": "братчина починить членства",
    "чинить членства": "братчина починить членства",
    "🤝 дипломатия": "братчина дипломатия",
    "🤝 предложить союз": "братчина предложить союз",
    "⚔ объявить войну": "братчина объявить войну",
    "🕊 мир": "братчина мир",
    "📤 выдать": "братчина выдать",
    "📜 свиток для всех": "братчина свиток",
    "✏ переименовать город": "переименовать",
    "📍 перенести город — 15 серебра": "перенести",
    "💥 начать заново": "начать заново",
    "✅ да, начать заново": "начать заново подтвердить",
}.items()}

TOP_LEVEL_COMMANDS = frozenset({
    "\u043a\u0430\u0440\u0442\u0430", "\u043c\u0435\u043d\u044e", "\u0433\u043b\u0430\u0432\u043d\u0430\u044f",
    "\u0434\u043e\u043c\u043e\u0439", "\u043d\u0430\u0437\u0430\u0434", "\u0432\u043b\u0435\u0432\u043e",
    "\u0432\u043f\u0440\u0430\u0432\u043e", "\u0432\u0432\u0435\u0440\u0445", "\u0432\u043d\u0438\u0437",
    "\u0441\u0442\u0440\u043e\u0438\u0442\u0435\u043b\u044c\u0441\u0442\u0432\u043e", "\u0432\u043b\u0430\u0434\u0435\u043d\u0438\u044f",
    "\u0430\u0440\u043c\u0438\u044f", "\u0438\u0441\u0441\u043b\u0435\u0434\u043e\u0432\u0430\u043d\u0438\u044f",
    "\u0438\u043d\u0444\u043e", "\u043d\u0430\u0441\u0442\u0440\u043e\u0439\u043a\u0438", "\u0441\u043f\u0438\u0441\u043a\u0438",
    "\u0431\u0440\u0430\u0442\u0447\u0438\u043d\u0430", "\u0432\u0435\u0441\u0442\u0438", "\u0442\u0435\u043a\u0443\u0449\u0438\u0435 \u0434\u0435\u043b\u0430",
    "\u0441\u0432\u0438\u0442\u043a\u0438", "\u043a\u0443\u0440\u0433\u0430\u043d\u044b", "\u0434\u043e\u0441\u0442\u0438\u0436\u0435\u043d\u0438\u044f",
    "\u0433\u043e\u0440\u043e\u0434",
    "\u043d\u0430\u0447\u0430\u0442\u044c \u0437\u0430\u043d\u043e\u0432\u043e", "\u043d\u0430\u0447\u0430\u0442\u044c \u0437\u0430\u043d\u043e\u0432\u043e \u043f\u043e\u0434\u0442\u0432\u0435\u0440\u0434\u0438\u0442\u044c",
})

TOP_BY_EMOJI = {
    "\U0001f3d7 \u0441\u0442\u0440\u043e\u0438\u0442\u0435\u043b\u044c\u0441\u0442\u0432\u043e": "\u0441\u0442\u0440\u043e\u0438\u0442\u0435\u043b\u044c\u0441\u0442\u0432\u043e",
    "\U0001f3df \u0432\u043b\u0430\u0434\u0435\u043d\u0438\u044f": "\u0432\u043b\u0430\u0434\u0435\u043d\u0438\u044f", "\U0001f3de \u0432\u043b\u0430\u0434\u0435\u043d\u0438\u044f": "\u0432\u043b\u0430\u0434\u0435\u043d\u0438\u044f",
    "\u2694 \u0430\u0440\u043c\u0438\u044f": "\u0430\u0440\u043c\u0438\u044f",
    "\U0001f5fa \u043a\u0430\u0440\u0442\u0430": "\u043a\u0430\u0440\u0442\u0430",
    "\U0001f4dc \u0438\u0441\u0441\u043b\u0435\u0434\u043e\u0432\u0430\u043d\u0438\u044f": "\u0438\u0441\u0441\u043b\u0435\u0434\u043e\u0432\u0430\u043d\u0438\u044f",
    "\U0001f6d2 \u0440\u044b\u043d\u043e\u043a": "\u0440\u044b\u043d\u043e\u043a",
    "\U0001f4cb \u043c\u0435\u043d\u044e": "\u043c\u0435\u043d\u044e",
    "\u23f3 \u0442\u0435\u043a\u0443\u0449\u0438\u0435 \u0434\u0435\u043b\u0430": "\u0442\u0435\u043a\u0443\u0449\u0438\u0435 \u0434\u0435\u043b\u0430",
    "\U0001f3f0 \u0433\u043e\u0440\u043e\u0434": "\u0433\u043e\u0440\u043e\u0434",
}

RES_TITLES = {
    "gold": "\u0417\u043e\u043b\u043e\u0442\u043e", "wood": "\u0414\u0435\u0440\u0435\u0432\u043e",
    "grain": "\u0415\u0434\u0430", "stone": "\u041a\u0430\u043c\u0435\u043d\u044c",
    "iron": "\u0416\u0435\u043b\u0435\u0437\u043e", "silver": "\u0421\u0435\u0440\u0435\u0431\u0440\u043e",
}
RES_ORDER = ["gold", "wood", "grain", "stone", "iron", "silver"]
INFO_TEXT = (
    "🏰 Племена Руси\n"
    "Текстовая стратегия в чате: развивай городище, копи войско, разведывай округу "
    "и бросай вызов соседям и диким племенам.\n\n"
    "💡 Внизу — главное меню. В списках выбирай действие цифрой, координаты "
    "указывай так: «карта X Y».\n"
    "════════════════════════\n"
    "🗺 Карта и походы\n"
    "  • «карта X Y» — точка мира (окно 10×10)\n"
    "  • «исследовать» — разведка вокруг города\n"
    "  • «патруль X Y» — разведка района\n"
    "  • «шпионаж X Y» — разведать чужой город\n"
    "  • «курганы» → «курган X Y» — найденные курганы\n"
    "  • «разорить лагерь X Y» — уничтожить лагерь ватаги\n"
    "════════════════════════\n"
    "⚔ Войско и бои\n"
    "  • «строить <здание>» / «улучшить <здание>» — стройка\n"
    "  • «нанять <юнит> N» — нанять войско\n"
    "  • «атака X Y» — поход на город (выбор вида и войска)\n"
    "  • «грабёж X Y» / «рабы X Y» — виды атаки\n"
    "  • «налёт X Y» / «осада X Y» — тяжёлые походы\n"
    "  • «вылазка X Y» — удар гарнизона по осаждающим\n"
        "  • «деблокада X Y» — союзная помощь осаждённому городу\n"
    "  • «отряд X Y пехота 10 обозники 2» — выбранный состав\n"
    "  • «подмога X Y» — подкрепление союзнику\n"
    "  • «сбор X Y» — ратный сбор братчины\n"
    "════════════════════════\n"
    "🏞 Владения\n"
    "  • «владения» — твои владения и доход\n"
    "  • «владение X Y» — карточка владения\n"
    "  • «владение захват X Y пехота 10 обозники 2» — захватить\n"
    "  • «владение гарнизон X Y» / «владение гарнизон возврат» — гарнизон\n"
    "════════════════════════\n"
    "🛒 Рынок\n"
    "  • «рынок выставить дерево 100 3» — выставить лот\n"
    "  • «рынок купить 1 10» — купить по номеру\n"
    "  • «рынок снять 1» — снять свой лот (остаток вернётся)\n"
    "  • «продать 100 дерево» — сбыть по бросовой цене\n"
    "  • «дань X Y дерево 100» — караван игроку\n"
    "════════════════════════\n"
    "📚 Остальное\n"
    "  • «исследования» — технологии\n"
    "  • «свитки» — свитки и усиления\n"
    "  • «братчина» — создай/вступь в братчину\n"
    "  • «текущие дела» — стройки, найм, походы\n"
    "  • «вести» — журнал событий\n"
    "  • «списки» — рейтинг городов\n"
    "  • «настройки» — переименовать/перенести город\n"
    "  • «достижения» — твои подвиги"
)


def command_name(text):
    return norm(text).split(" ", 1)[0] if norm(text) else ""

def norm(text):
    t = _btn_key(text)
    if t.startswith("⛏ курган ур.") and len(t.split()) >= 4: return t.rstrip("!.,?:")
    t = re.sub(r"[!.,?:]+$", "", t).rstrip()
    if t in ("⬅", "⬆", "➡", "⬇"): return {"⬅":"влево", "⬆":"вверх", "➡":"вправо", "⬇":"вниз"}[t]
    if t in ("⬅ влево", "⬅ назад"): return "влево" if t.endswith("влево") else "назад"
    if t in ("⬇ вниз", "⬆ вверх", "➡ вправо"): return t.split(" ", 1)[1]
    if t in ("↩ назад", "назад"): return "назад"
    if t == "🏠 домой": return "домой"
    if t == "🔍 исследовать": return "исследовать"
    if t == "⛏ курганы": return "курганы"
    if t == "🏰 город": return "город"
    return MENU_ALIASES.get(t, t)

def fmt_duration(sec):
    if sec >= 3600:
        return f"{sec // 3600} \u0447 {(sec % 3600) // 60} \u043c\u0438\u043d"
    if sec >= 60:
        return f"{sec // 60} \u043c\u0438\u043d {sec % 60} \u0441"
    return f"{sec} \u0441"

def fmt_cost(cost):
    return ", ".join(f"{v} {RES_TITLES.get(k, k).lower()}" for k, v in cost.items())

def city_of(player):
    return player["city_name"] or "\u041d\u043e\u0432\u043e\u0435 \u0433\u043e\u0440\u043e\u0434\u0438\u0449\u0435"

def _visual_width(s):
    return _vwidth(s)


def _vwidth(s):
    w = 0
    for ch in s:
        o = ord(ch)
        w += 2 if (o >= 0x1F000 or 0x2300 <= o <= 0x27BF) else 1
    return w

def two_column_block(left, right, gap=7):
    width = max((_vwidth(line) for line in left), default=0) + gap
    rows = max(len(left), len(right))
    lines = []
    for i in range(rows):
        l = left[i] if i < len(left) else ""
        r = right[i] if i < len(right) else ""
        pad = " " * max(1, width - _vwidth(l))
        lines.append((l + pad + r).rstrip() if not l else l + pad + r)
    return "\n".join(lines)


async def ensure_coords(player):
    if player.get("map_x") is not None:
        return player
    x, y = worldmap.random_free_coords()
    occupied = await db.get_all_city_coords()
    while (x, y) in occupied:
        x, y = worldmap.random_free_coords()
    await db.set_coords(player["vk_id"], x, y)
    player["map_x"] = x
    player["map_y"] = y
    return player

# --- Map ---
async def send_map(message, player, cx=None, cy=None):
    from game.worldmap import frame_bounds, render_viewport, biome_name, biome_square
    x0 = int(cx if cx is not None else player.get('map_x') or 100)
    y0 = int(cy if cy is not None else player.get('map_y') or 100)
    bx0, by0, bx1, by1 = frame_bounds(x0, y0)
    foreign = [c for c in await db.get_cities_in_area(bx0, by0, bx1, by1) if int(c['vk_id']) != int(player['vk_id'])]
    await db.cleanup_estates_in_area(bx0, by0, bx1, by1)
    estates = await db.get_estates_in_area(bx0, by0, bx1, by1)
    camps = await db.get_camps_in_area(bx0, by0, bx1, by1)
    discoveries = await db.get_discoveries(player['vk_id'])
    my_x = player.get('map_x') or 100
    my_y = player.get('map_y') or 100
    cities = {(c['map_x'], c['map_y']): True for c in foreign}
    kurgans = {(d['x'], d['y']): True for d in discoveries if bx0 <= d['x'] <= bx1 and by0 <= d['y'] <= by1}
    estate_marks = {(e['x'], e['y']): True for e in estates if bx0 <= e['x'] <= bx1 and by0 <= e['y'] <= by1}
    camp_marks = {(c['x'], c['y']): True for c in camps}
    viewport = render_viewport(bx0 + 5, by0 + 5, cities, home_xy=(my_x, my_y), kurgans=kurgans, estates=estate_marks, camps=camp_marks)
    visible_discoveries = [d for d in discoveries if bx0 <= d['x'] <= bx1 and by0 <= d['y'] <= by1]
    visible_estates = [e for e in estates if bx0 <= e['x'] <= bx1 and by0 <= e['y'] <= by1]
    kb = kb_map_keyboard(foreign, visible_discoveries, visible_estates, camps)
    header = '🗺 Карта мира — участок {}–{} × {}–{}\n'.format(bx0, bx1, by0, by1)

    coords = '📍 Центр: ({};{}) · биом: {} {}\n\n'.format(my_x, my_y, biome_name(my_y), biome_square(my_y))
    await message.answer(header + coords + viewport, keyboard=kb)
    await db.set_menu(player["vk_id"], 'map:{}:{}'.format(bx0, by0))


# --- Scouting ---
async def try_scout(message, player, x, y):
    army = await db.get_army(player["vk_id"])
    levels = await db.get_levels(player["vk_id"])
    guild = levels.get("scout_guild", {}).get("level", 0)
    if army.get("flying", 0) < 1 and guild < 1:
        await message.answer("Некого послать. Нужна Гильдия разведчиков.")
        return
    if await db.get_scout(player["vk_id"]):
        await message.answer("Птицы уже в небе. Дождись.")
        return
    from game import scrolls as sc_mod
    dist = worldmap.distance(player["map_x"], player["map_y"], x, y)
    dur = worldmap.travel_seconds(player["map_x"], player["map_y"], x, y,
        base=config.SCOUT_BASE_TIME, per_dist=config.SCOUT_PER_DIST,
        speed_mult=await sc_mod.speed_mult(player["vk_id"]) * await march_science_mult(player))
    await db.start_scout(player["vk_id"], x, y, int(time.time()) + dur)
    await message.answer(f"👁 Птицы взлетели к ({x};{y}). Расстояние: {dist} клеток, вернутся через {fmt_duration(dur)}.")


async def build_scout_report(vk_id, x, y):
    terrain = worldmap.terrain_at(x, y)
    lines = [f"👁 Птицы вернулись с ({x};{y}):", f"Местность: {terrain} — {worldmap.terrain_name(terrain)}"]
    camp = await db.get_camp_at(x, y)
    if camp:
        from game.raids import camp_guards
        lines.append("🔥 Лагерь ватаги! Охрана: ~{} воинов.".format(camp_guards(camp["power"])))
        lines.append("Уничтожь его: «разорить лагерь {} {}».".format(x, y))
        return "\n".join(lines)
    city = await db.get_city_at(x, y)
    if city is None:
        lines.append("Жилья не видно — глушь.")
        return "\n".join(lines)
    city = _as_dict(city)
    nation = NATIONS.get(city["nation"], {})
    lines.append(f"🏰 Городище «{city['city_name']}»")
    lines.append(f"Хозяин: {city['name']}, племя {nation.get('emoji', "")}{nation.get('title', "")}")
    tlevels = await db.get_levels(city["vk_id"])
    town_level = tlevels.get("gorodishe", {}).get("level", 0)
    lines.append("🏛 Городище: ур. {}".format(town_level))
    stockade = tlevels.get("chastokol", {}).get("level", 0)
    lines.append("🛡 Укрепления: Частокол ур. {}".format(stockade))
    army = await db.get_army(city["vk_id"])
    # Приблизительный доклад: отклонение ±30% по каждому роду.
    approx_lines = []
    total_approx = 0
    for slot, count in army.items():
        if not count:
            continue
        guess = max(1, round(count * random.uniform(0.7, 1.3)))
        approx_lines.append("  • {}: ~{}".format(UNIT_BY_CODE.get(slot).title if UNIT_BY_CODE.get(slot) else slot, guess))
        total_approx += guess
    if approx_lines:
        lines.append("⚔ Войско (примерно):")
        lines.extend(approx_lines)
        lines.append("⚔ Всего: ~{} воинов".format(total_approx))
    else:
        lines.append("⚔ Войско: не видно — город почти беззащитен")
    # Подкрепление: чужие гарнизоны на клетке города.
    garrisons = await db.get_garrisons_at(city["map_x"], city["map_y"])
    help_units = 0
    for g in garrisons:
        if int(g.get("owner_vk_id")) != int(city["vk_id"]):
            help_units += sum(g.get("army", {}).values())
    if help_units:
        lines.append("🛡 Подмога: ~{} воинов извне".format(max(1, round(help_units * random.uniform(0.7, 1.3)))))
    wealth = sum(city.get(k, 0) for k in ("gold", "wood", "grain", "stone", "iron"))
    tier = "богато" if wealth >= 6000 else ("средне" if wealth >= 1500 else "бедно")
    lines.append(f"Амбары: {tier}")
    return "\n".join(lines)


# --- Common UI and screens ---
def kb_map_keyboard(foreign, kurgans, estates, camps=None):
    kb = Keyboard()
    kb.row().add(Text("⬅")).add(Text("⬆")).add(Text("➡"))
    kb.row().add(Text("⬇")).add(Text("🏠 домой"))
    kb.row().add(Text("🔍 Исследовать")).add(Text("⛏ Курганы"))
    for row in foreign or []:
        x, y = row.get("map_x"), row.get("map_y")
        if x is not None and y is not None:
            name = (row.get("city_name") or "Город")[:16]
            kb.row().add(Text("🏰 {} ({};{})".format(name, x, y)))
    for row in kurgans or []:
        kb.row().add(Text("⛏ Курган ур.{} {} {}".format(row.get("tier", 1), row["x"], row["y"])))
    for row in estates or []:
        from game.estates import TYPE_BY_CODE
        typ = TYPE_BY_CODE.get(row.get("type"))
        kb.row().add(Text("🏞 {} ур.{} {} {}".format(typ.title if typ else "Владение", row.get("tier", 1), row["x"], row["y"])))
    for row in camps or []:
        kb.row().add(Text("🔥 Лагерь {} {}".format(row["x"], row["y"])))
    kb.row().add(Text("Назад"))
    return kb.get_json()


def _as_dict(row):
    return dict(row) if row is not None and hasattr(row, "keys") else (row or {})


def progress_line(rating):
    from game.ranks import progress_line as _progress_line
    return _progress_line(rating)


async def notify(vk_id, text, kind="general", keyboard=None):
    now = time.monotonic()
    key = (int(vk_id), kind)
    last = _notification_last_sent.get(key, 0.0)
    if now - last < config.NOTIFY_MIN_INTERVAL_SEC:
        return False
    _notification_last_sent[key] = now
    # VK отклоняет сообщения длиннее 4096 символов; полная версия и так
    # сохранена в «Вестях», поэтому уведомление несёт только начало текста.
    if len(text) > 4000:
        text = text[:4000] + "\n… (полная версия в «Вестях»)"
    await db.add_notification(vk_id, text)
    try:
        await bot.api.messages.send(peer_id=int(vk_id), message=text,
                                    keyboard=keyboard or "",
                                    random_id=int(time.time() * 1000) % 2147483647)
    except Exception as exc:
        log.warning("notify failed for %s: %s", vk_id, exc)
    return True


def _short_report(text: str, max_lines: int = 8) -> str:
    """Первые max_lines строк отчёта + многоточие, если он длиннее."""
    lines = text.splitlines()
    if len(lines) <= max_lines:
        return text
    return "\n".join(lines[:max_lines]) + "\n…"


def kb_full_report(entry_id: int = 0):
    kb = Keyboard().row()
    kb.add(Text("📜 Полный отчёт {}".format(entry_id) if entry_id else "📜 Полный отчёт"))
    return kb.get_json()


async def notify_battle(vk_id, text, entry_id=0):
    """Уведомление о бое: только первые 8 строк + кнопка «Полный отчёт»."""
    short = _short_report(text)
    kb = kb_full_report(entry_id) if len(text.splitlines()) > 8 else None
    await notify(vk_id, short, kind="battle", keyboard=kb)


async def send_profile(message, player):
    player = _as_dict(player)
    from game.ranks import compute_rating, title_for
    levels = await db.get_levels(player["vk_id"])
    army = await db.get_army(player["vk_id"])
    learned = await db.get_sciences(player["vk_id"])
    rating = compute_rating(player, levels, learned)
    pop = tick.population(levels, player.get("population_debt", 0) or 0)
    attack = __import__("game.estates", fromlist=["attack_power"]).attack_power(army, learned)
    defense = __import__("game.raids", fromlist=["defense_power"]).defense_power(army, levels.get("chastokol", {}).get("level", 0), learned=learned)
    nation = NATIONS.get(player.get("nation"), {})
    city_level = levels.get("gorodishe", {}).get("level", 0)
    capacity = storage_cap(levels.get("kleti", {}).get("level", 0))
    estates = await db.get_estates(player["vk_id"])
    artefacts = await db.get_artefacts(player["vk_id"])
    lines = [
        "🌾 🏰 {} — координаты ({};{})".format(city_of(player), player.get("map_x", "?"), player.get("map_y", "?")),
        "👤 {}, племя «{}» — {}".format(player.get("name", "Игрок"), nation.get("title", "народ"), title_for(rating)),
        "──────────────────────",
        "💰 Казна + Приход + Расход",
    ]
    income = tick.production_per_hour(levels, player["nation"], learned)
    expense = tick.upkeep_per_hour(army)
    for res in RES_ORDER:
        inc = income.get(res, 0)
        out = expense.get(res, 0)
        suffix = " ({})/ч".format(" ".join(filter(None, ["+{}".format(round(inc, 1)) if inc else "", "−{}".format(round(out, 1)) if out else ""]))) if inc or out else ""
        lines.append("{} {}: {}{}".format(EMOJI.get(res, "•"), RES_TITLES[res], player.get(res, 0), suffix))
    science_rate = tick.science_per_hour(levels, learned)
    lines.append("🧠 Наука: {} (+{}/ч)".format(round(player.get("science_points", 0) or 0, 1), round(science_rate, 2)))
    lines.append("💰 Налог: +{}/ч".format(round(tick.tax_gold_per_hour(levels, player.get("population_debt", 0) or 0), 1)))
    # Предупреждения о дефиците еды и жалования.
    warnings = []
    grain_deficit = round(expense.get("grain", 0) - income.get("grain", 0), 1)
    if grain_deficit > 0:
        warnings.append("🍞 Еды не хватает (−{}/ч): запасы зерна иссякают. Улучши Мельницу или распусти лишнее войско.".format(grain_deficit))
    gold_inc = income.get("gold", 0) + tick.tax_gold_per_hour(levels, player.get("population_debt", 0) or 0)
    gold_deficit = round(expense.get("gold", 0) - gold_inc, 1)
    if gold_deficit > 0:
        warnings.append("💰 Жалование не покрывается (−{}/ч): казна иссякает. Открой Золотой прииск или распусти лишнее войско.".format(gold_deficit))
    if warnings:
        lines.append("⚠ " + "\n⚠ ".join(warnings))
    lines.append("──────────────────────")
    lines.append("⚔ Войско: {} | 🛡 Оборона: {} | 🏞 Владений: {}".format(sum(army.values()), round(defense), len(estates)))
    lines.append("👥 Население: {}/{} | 🌾 Амбары: {}".format(pop, tick.population_capacity(levels), capacity))
    lines.append("📖 Знаний: {}/{}".format(len(learned), len(SCIENCES)))
    if artefacts:
        lines.append("🧿 Артефакты:")
        from game.artefacts import ARTEFACT_BY_CODE
        for code, count in artefacts.items():
            item = ARTEFACT_BY_CODE.get(code)
            if item and count: lines.append("  • {} ×{} — {}".format(item.title, count, item.desc))
    else:
        lines.append("🧿 Артефакты:")
    lines.append("⭐ Рейтинг: {} ({})".format(rating, progress_line(rating)))
    lines.append("🏛 Городище: ур. {}".format(city_level))
    lines.append("🏳 Знамя рати: {}".format("поднято" if sum(army.values()) else "не выставлено"))
    from game.scrolls import SCROLL_BY_CODE as _SBC, time_left as _scroll_time
    _buffs = await db.get_active_buffs(player["vk_id"])
    if _buffs:
        for _code, _until in _buffs.items():
            _s = _SBC.get(_code)
            if _s:
                lines.append("📜 {}: {}".format(_s.title, _scroll_time(_until)))
    else:
        lines.append("📜 Свитки: нет")
    lines.append("──────────────────────")
    await message.answer("\n".join(lines), keyboard=kb_main())


def kb_build_categories():
    kb = Keyboard()
    for i, (code, data) in enumerate(CATEGORIES.items(), 1):
        if (i - 1) % 2 == 0: kb.row()
        kb.add(Text("{} {}".format(i, data["title"])))
    kb.row().add(Text("Назад"))
    return kb.get_json()


async def send_construction_categories(message, player):
    lines = ["🏗 Строительство — выбери раздел:"]
    levels = await db.get_levels(player["vk_id"])
    for i, (code, data) in enumerate(CATEGORIES.items(), 1):
        built = sum(1 for c in data.get("codes", []) if levels.get(c, {}).get("level", 0) > 0)
        lines.append("{}. {} (построено {}/{})".format(i, data["title"], built, len(data.get("codes", []))))
    await message.answer("\n".join(lines), keyboard=kb_build_categories())
    await db.set_menu(player["vk_id"], "build")


async def send_build_category(message, player, cat):
    data = CATEGORIES.get(cat)
    if not data:
        await message.answer("Нет такого раздела.")
        return
    levels = await db.get_levels(player["vk_id"])
    lines = ["🏗 {} — выбери здание:".format(data["title"])]
    for i, code in enumerate(data.get("codes", []), 1):
        b = BUILDING_BY_CODE[code]
        lvl = levels.get(code, {}).get("level", 0)
        lines.append("{}. {} — ур. {}/{}".format(i, b.emoji + " " + b.title, lvl, b.max_level))
    kb = kb_numbers(len(data.get("codes", [])))
    await message.answer("\n".join(lines), keyboard=kb)
    await db.set_menu(player["vk_id"], "constr_cat:{}:{}".format(cat, len(data.get("codes", []))))


async def send_building_detail(message, player, code, cat=None):
    b = BUILDING_BY_CODE.get(code)
    if not b:
        await message.answer("Нет такого здания.")
        return
    levels = await db.get_levels(player["vk_id"])
    lvl = levels.get(code, {}).get("level", 0)
    target = min(b.max_level, lvl + 1)
    if cat is None:
        cat = next((c for c, data in CATEGORIES.items() if code in data.get("codes", [])), "")
    upgrade_txt = ""
    current_value = lvl
    next_value = target
    upgrade_txt = "📈 Улучшение: {} → {} (изменение {})".format(current_value, next_value, next_value - current_value)
    text = ["{} {}".format(b.emoji, b.title), b.desc, "Уровень: {}/{}".format(lvl, b.max_level)]
    text.append(building_parameter_text(b, lvl, player["nation"]))
    if target > lvl:
        text.append("📈 При улучшении: {}".format(building_parameter_text(b, target, player["nation"])))
    if target > lvl:
        text.append("\n📈 Улучшение: {} → {}".format(lvl, target))
        text.append("Стоимость: {}".format(fmt_cost(cost_for(b, target))))
        text.append("Время: {}".format(fmt_duration(build_time_sec(b, target))))
    if lvl > 0:
        text.append("\n🧱 Снести здание — вернётся 80% вложений")
    keyboard = Keyboard().row()
    if target > lvl:
        keyboard.add(Text("🏗 Улучшить {}".format(b.title)))
    if lvl > 0 and code != "gorodishe":
        keyboard.add(Text("🧱 Снести {}".format(b.title)))
    keyboard.row().add(Text("Назад"))
    await message.answer("\n".join(text), keyboard=keyboard.get_json())
    await db.set_menu(player["vk_id"], "building:{}:cat={}".format(code, cat) if cat else "building:{}".format(code))


def building_parameter_text(b, level, nation):
    if level <= 0:
        return "Параметры: не построено"
    if b.prod_resource == "storage":
        return "Параметр: вместимость амбаров {}".format(storage_cap(level))
    if b.prod_resource == "people":
        per_house = BUILDING_BY_CODE["izby"].prod_per_level
        return "Параметр: население +{} (выращивает до {} еды/ч)".format(
            level * per_house, round(level * per_house * config.POP_FOOD_PER_HOUR, 1))
    if b.prod_resource:
        return "Параметр: {} +{}/ч".format(RES_TITLES.get(b.prod_resource, b.prod_resource), round(prod_for(b, level, nation), 1))
    if b.code == "chastokol":
        return "Параметр: оборона +{}".format(level * 100)
    bonus = extra_bonus_text(b, level)
    if bonus:
        return "Параметр: {}".format(bonus)
    return "Параметр: уровень {}".format(level)


async def send_buildings_list(message, player):
    levels = await db.get_levels(player["vk_id"])
    lines = ["🏛 Здания — {}".format(city_of(player))]
    for code, data in sorted(levels.items(), key=lambda item: item[1].get("level", 0)):
        if data.get("level", 0) > 0:
            b = BUILDING_BY_CODE.get(code)
            if b: lines.append("{} {} — ур. {}\n{}".format(b.emoji, b.title, data["level"], building_parameter_text(b, data["level"], player["nation"])))
    await message.answer("\n".join(lines) if len(lines) > 1 else "Пока ничего не построено. Открой «Строительство».", keyboard=kb_main())


_UNIT_NOM = {
    "melee": "пехота", "cavalry": "конница", "ranged": "стрелки",
    "flying": "ловчие птицы", "healer": "целители", "caster": "жрецы",
    "mercenary": "наёмники", "carrier": "обозники",
}


def unit_stats_line(u) -> str:
    """Статы юнита одной строкой: атака · здоровье · защита."""
    atk = "{}-{}".format(*u.attack) if u.attack else "—"
    return "⚔ Атака: {} · ❤ Здоровье: {} · 🛡 Защита: {}".format(atk, u.health, u.defense)


def counter_matchup(code: str) -> str:
    """Обе стороны контр-таблицы юнита: кого бьёт («Сильна против»)
    и кто бьёт его («Уязвима к»). Пустая строка, если отношений нет."""
    from game.battle import COUNTERS
    strong = []
    for dst, mult in COUNTERS.get(code, {}).items():
        strong.append("{} +{}%".format(_UNIT_NOM.get(dst, dst), int(mult * 100)))
    weak = []
    for attacker, targets in COUNTERS.items():
        if attacker != code and code in targets:
            weak.append("{} +{}%".format(_UNIT_NOM.get(attacker, attacker), int(targets[code] * 100)))
    parts = []
    if strong:
        parts.append("⚔ Сильна против: {}".format(", ".join(strong)))
    if weak:
        parts.append("🛡 Уязвима к: {}".format(", ".join(weak)))
    return "\n".join(parts)


def counter_hint(code: str) -> str:
    """Эффективность юнита против контр-типов: «контрит X (+N% атаки)»."""
    from game.battle import COUNTERS
    accusative = {
        "melee": "пехоту", "cavalry": "конницу", "ranged": "стрелков",
        "flying": "ловчих птиц", "healer": "целителей", "caster": "жрецов",
        "mercenary": "наёмников", "carrier": "обозников",
    }
    parts = []
    for dst, mult in COUNTERS.get(code, {}).items():
        parts.append("контрит {} (+{}% атаки)".format(accusative.get(dst, dst), int(mult * 100)))
    return " — " + ", ".join(parts) if parts else ""


async def send_army_menu(message, player):
    army = await db.get_army(player["vk_id"])
    levels = await db.get_levels(player["vk_id"])
    learned = await db.get_sciences(player["vk_id"])
    from game.estates import attack_power
    from game.raids import defense_power
    total = sum(army.values())
    banner = "🏳 Знамя рати: поднято · поддерживает дух войска" if total else "🏳 Знамя рати: нет войска"
    lines = ["⚔ Армия — {}".format(city_of(player)), banner, "⚔ Сила атаки: {} | 🛡 Оборона: {} | 👥 Воинов: {}".format(attack_power(army, learned), round(defense_power(army, levels.get("chastokol", {}).get("level", 0), learned=learned)), total), "Выбери род войск:"]
    now = int(time.time())
    for i, u in enumerate(UNITS, 1):
        count = army.get(u.code, 0)
        lines.append("{}. {} — в наличии: {}. ✅{}".format(i, u.title, count, counter_hint(u.code)))
        lines.append("   {}".format(unit_stats_line(u)))
    salary = tick.upkeep_per_hour(army)
    if salary: lines.append("\nЖалование всего: {}".format(", ".join("{} -{}/ч".format(RES_TITLES[r], round(v, 1)) for r, v in salary.items())))
    for training in await db.get_trainings(player["vk_id"]):
        lines.append("⏳ Найм: {} ×{} — {}".format(ru_name(training["slot"]), training["count"], fmt_duration(max(0, training["ready_at"] - now))))
    limit = await training_queue_limit(player["vk_id"])
    lines.append("\n📋 Очереди найма: {}/{} · Выбери юнит цифрой для найма:".format(len(await db.get_trainings(player["vk_id"])), limit))
    lines.append("💸 «Распустить <род>» — вернуть 20% затрат на войско.")
    has_troops = [u.code for u in UNITS if army.get(u.code, 0) > 0]
    await message.answer("\n".join(lines), keyboard=kb_army(has_troops))
    await db.set_menu(player["vk_id"], "army")


async def send_unit_card(message, player, code):
    u = UNIT_BY_CODE.get(code)
    if not u:
        await message.answer("Не знаю такого войска.")
        return
    cost = unit_cost(u, player["nation"])
    # Сколько войск этого рода потянет текущая казна (по узкому ресурсу).
    affordable = None
    for res, amount in cost.items():
        can = int(player.get(res, 0)) // amount if amount else 10 ** 9
        affordable = can if affordable is None else min(affordable, can)
    affordable = affordable or 0
    if affordable >= 1:
        pocket = "\n💰 Казна позволяет нанять ещё: {}".format(affordable)
    else:
        pocket = "\n💰 В казне не хватает даже на одного."
    matchup = counter_matchup(code)
    if matchup:
        matchup = "\n" + matchup
    role = "\n" + u.role if u.role else ""
    warning = ""
    if code == "mercenary":
        warning = "\n⚠️ ВНИМАНИЕ: наёмники гибнут в первом ударе целиком — лекари их не спасут. Одноразовое войско!"
    await message.answer("{}\n{}\n{}{}{}\nЦена: {}\nЖалование: {}{}{}".format(
        u.title, u.desc, unit_stats_line(u), role, warning, fmt_cost(cost), fmt_cost(u.salary), pocket, matchup), keyboard=kb_hire())
    await db.set_menu(player["vk_id"], "unit:{}".format(code))


async def send_science_menu(message, player, done_codes=None):
    done = await db.get_sciences(player["vk_id"])
    research = await db.get_research(player["vk_id"])
    levels = await db.get_levels(player["vk_id"])
    p = await db.get_player(player["vk_id"])
    lines = ["📜 Исследования — 🧠 знаний: {}".format(round(p["science_points"] if p else 0, 1)), "Доступные технологии:"]
    available = [s for s in SCIENCES if s.code not in done]
    for i, sci in enumerate(available, 1): lines.append("{}. {} — {} ({} 🧠)".format(i, sci.title, sci.effect, sci.sp))
    if research: lines.append("\n⏳ Сейчас изучается: {}".format(SCIENCE_BY_CODE.get(research["code"], type("Science", (), {"title": research["code"]})()).title))
    await message.answer("\n".join(lines), keyboard=kb_numbers(len(available)))
    await db.set_menu(player["vk_id"], "research")


async def send_notifications_menu(message, player):
    history = await db.get_history(player["vk_id"])
    rows = await db.get_notifications(player["vk_id"])
    unread = await db.unread_notifications_count(player["vk_id"])
    lines = ["📜 Вести — летопись и известия"]
    if history:
        # Последний бой показываем полным отчётом, остальное — кратко.
        latest = next((h for h in history if h.get("full_text")), None)
        if latest:
            lines.append("\n📜 Полный отчёт последнего боя:")
            lines.append("{} {}".format(latest.get("icon", "•"), latest["title"]))
            lines.append(latest["full_text"])
        lines.append("\n🏛 Летопись (бои и походы):")
        for h in history:
            if h.get("id") == (latest.get("id") if latest else None):
                continue
            _t = h["title"]
            if h.get("result"):
                _t += " — " + h["result"]
            lines.append("{} {}".format(h.get("icon", "•"), _t))
    if rows:
        lines.append("\n📨 Известия:")
        for row in reversed(rows): lines.append("• {}".format(row["text"]))
    if not history and not rows:
        lines.append("Пока пусто: впереди славные дела.")
    if unread:
        lines.append("\n🔔 Непрочитанных: {}".format(unread))
    await db.mark_notifications_read(player["vk_id"])
    await message.answer("\n".join(lines), keyboard=kb_menu())
    # Важно: выставляем собственное меню, иначе «Назад» (например, после просмотра
    # полного отчёта — menu осталось history:N) зацикливалось на самих «Вестях».
    await db.set_menu(player["vk_id"], "notifications")


async def send_history_entry(message, player, entry_id):
    """Полный отчёт конкретной записи летописи (кнопка из уведомления о бое)."""
    h = await db.get_history_entry(int(entry_id), player["vk_id"])
    if not h:
        await message.answer("Запись не найдена в летописи.")
        return
    lines = ["📜 {} {}".format(h.get("icon", "•"), h["title"])]
    if h.get("full_text"):
        lines.append(h["full_text"])
    elif h.get("result"):
        lines.append(h["result"])
    else:
        lines.append("Подробностей нет.")
    kb = Keyboard().row().add(Text("Назад")).get_json()
    await message.answer("\n".join(lines), keyboard=kb)
    await db.set_menu(player["vk_id"], "history:{}".format(entry_id))


async def send_tasks_menu(message, player):
    now = int(time.time())
    lines = ["⏳ Текущие дела — {}".format(city_of(player))]

    # Стройки: все здания с назначенным уровнем (target_level не пуст).
    levels = await db.get_levels(player["vk_id"])
    building_rows = [
        (code, data) for code, data in levels.items()
        if data.get("target_level") and data.get("ready_at")
    ]
    for code, data in sorted(building_rows, key=lambda item: item[1]["ready_at"]):
        b = BUILDING_BY_CODE.get(code)
        lines.append("🔨 {} → ур. {} — {}".format(
            b.title if b else code, data["target_level"],
            fmt_duration(max(0, data["ready_at"] - now))))

    research = await db.get_research(player["vk_id"])
    if research:
        sci = SCIENCE_BY_CODE.get(research["code"])
        lines.append("📚 Исследование: {} — {}".format(
            sci.title if sci else research["code"],
            fmt_duration(max(0, research["ready_at"] - now))))

    for training in await db.get_trainings(player["vk_id"]):
        lines.append("⚔ Найм: {} ×{} — {}".format(
            ru_name(training["slot"]), training["count"],
            fmt_duration(max(0, training["ready_at"] - now))))

    # Экспедиции на курганы: показываем каждую.
    from game.kurgans import TIERS as _TIERS
    for exp in await db.get_expeditions(player["vk_id"]):
        tier = next((t for t in _TIERS if t.tier == exp.get("tier", 1)), _TIERS[0])
        lines.append("⛏ Экспедиция: {} ({},{}) — {}".format(
            tier.title, exp.get("x", "?"), exp.get("y", "?"),
            fmt_duration(max(0, exp.get("ready_at", now) - now))))

    from game.military import march_type as _mt
    for march in await db.get_marches(player["vk_id"]):
        mt = _mt(march.get("kind", "attack"))
        lines.append("⚔ Поход: {} на ({},{}) — {}".format(
            mt.title, march.get("x", "?"), march.get("y", "?"),
            fmt_duration(max(0, march.get("ready_at", now) - now))))

    scout = await db.get_scout(player["vk_id"])
    if scout:
        lines.append("👁 Разведка ({},{}) — {}".format(
            scout.get("x", "?"), scout.get("y", "?"),
            fmt_duration(max(0, scout.get("ready_at", now) - now))))

    patrol = await db.get_patrol(player["vk_id"])
    if patrol:
        lines.append("🛡 Патруль ({},{}) — {}".format(
            patrol.get("x", "?"), patrol.get("y", "?"),
            fmt_duration(max(0, patrol.get("ready_at", now) - now))))

    spy = await db.get_spy_mission(player["vk_id"])
    if spy:
        lines.append("🕵 Шпионаж ({},{}) — {}".format(
            spy.get("x", "?"), spy.get("y", "?"),
            fmt_duration(max(0, spy.get("ready_at", now) - now))))

    # Активные лагеря рядом с городом: показываем реальную зону угрозы.
    from game.raids import RAID_RADIUS
    nearby_camps = []
    for camp in await db.get_camps():
        distance = worldmap.distance(
            int(player.get("map_x") or 0), int(player.get("map_y") or 0),
            int(camp["x"]), int(camp["y"]),
        )
        if distance <= RAID_RADIUS:
            nearby_camps.append((distance, camp))
    for distance, camp in sorted(nearby_camps, key=lambda item: (item[0], item[1]["id"])):
        lines.append("🔥 Лагерь ватаги ({}, {}) — {} клеток от города; угроза в радиусе {}".format(
            camp["x"], camp["y"], distance, RAID_RADIUS))

    # Предупреждаем только о живом лагере, который реально может выбрать этот город.
    threat_camps = []
    for distance, camp in nearby_camps:
        candidates = await _raid_candidates(int(camp["x"]), int(camp["y"]))
        if any(candidate[0] == int(player["vk_id"]) for candidate in candidates):
            threat_camps.append((distance, camp))
    for distance, camp in threat_camps:
        lines.append("⚠ Город в зоне угрозы лагеря ({}, {}) — {} клеток; следующий набег может начаться в ближайшем цикле.".format(
            camp["x"], camp["y"], distance))

    # Активные осады: таймер и остаток припасов видны обеим сторонам.
    for siege in await db.get_sieges_for_player(player["vk_id"]):
        role = "осаждаешь" if int(siege["attacker_vk_id"]) == int(player["vk_id"]) else "город осаждён"
        lines.append("⚔ Осада: {} ({}, {}) — {} · припасы {}%".format(
            role, siege["x"], siege["y"],
            fmt_duration(max(0, siege["ends_at"] - now)), siege["supplies"]))

    # Ватаги на подходе: лагерь в точке, таймер до прибытия.
    for raid in await db.get_pending_raids(player["vk_id"]):
        origin = ""
        if raid.get("x") is not None and raid.get("y") is not None:
            origin = " из ({},{})".format(raid["x"], raid["y"])
        lines.append("🔥 Ватага{} движется к городу — прибудет через {}".format(
            origin, fmt_duration(max(0, int(raid["arrive_at"]) - now))))

    for caravan in await db.get_transfers(player["vk_id"]):
        res_txt = ", ".join("{} ×{}".format(RES_TITLES.get(r, r), v) for r, v in caravan.get("res", {}).items())
        lines.append("🐎 Караван: {} → ({},{}) — {}".format(
            res_txt, caravan.get("x", "?"), caravan.get("y", "?"),
            fmt_duration(max(0, caravan.get("ready_at", now) - now))))

    if len(lines) == 1:
        lines.append("Свободно: долгих дел нет.")
    await message.answer("\n".join(lines), keyboard=kb_main())
    await db.set_menu(player["vk_id"], "tasks")


async def send_achievements_menu(message, player):
    from game.achievements import ACHIEVEMENTS
    have = await db.get_achievements(player["vk_id"])
    lines = ["🏅 Достижения — {}/{}".format(len(have), len(ACHIEVEMENTS))]
    for a in ACHIEVEMENTS:
        mark = "✅" if a["code"] in have else "▫️"
        lines.append("{} {} — {}".format(mark, a["title"], a["desc"]))
    await message.answer("\n".join(lines), keyboard=kb_menu())
    await db.set_menu(player["vk_id"], "achievements")


async def send_market_menu(message, player):
    orders = await db.get_market_orders()
    mine = [o for o in orders if int(o.get("seller_vk_id", -1)) == int(player["vk_id"])]
    lines = [
        "🛒 Рынок — торжище руси",
        "══════════════════════",
        "📌 Выставить: «рынок выставить <ресурс> <кол-во> <цена>»",
        "   ▶ пример: рынок выставить дерево 100 3",
        "🛍 Купить: «рынок купить <номер> <кол-во>»",
        "   ▶ пример: рынок купить 1 10",
        "❌ Снять свой лот: «рынок снять <номер>» (вернётся остаток)",
        "💡 Лот висит до 48 часов, потом снимается сам. Цена в золоте за 1 ед.",
        "══════════════════════",
        "Лоты в продаже:",
    ]
    if not orders:
        lines.append("  Пока пусто — выставь первый лот!")
    for row in orders[:20]:
        own = " (твой, снять: рынок снять {})".format(row["id"]) if int(row.get("seller_vk_id", -1)) == int(player["vk_id"]) else ""
        lines.append("  #{} {}: {} шт. — {} зол./шт.{}".format(
            row["id"], RES_TITLES.get(row["resource"], row["resource"]),
            row["remaining"], row["price"], own))
    await message.answer("\n".join(lines), keyboard=kb_main())
    await db.set_menu(player["vk_id"], "market")


# --- Construction, recruitment, scouting and expeditions ---
async def try_build(message, player, b):
    levels = await db.get_levels(player["vk_id"])
    cur = levels.get(b.code, {}).get("level", 0)
    target = cur + 1
    if target > b.max_level:
        await message.answer("{} уже на максимальном уровне {}.".format(b.title, b.max_level))
        return
    town_level = levels.get("gorodishe", {}).get("level", 1)
    if b.code != "gorodishe":
        # Каждый уровень Городища открывает +2 уровня всем остальным постройкам.
        cap = min(b.max_level, town_level * 2)
        if target > cap:
            needed = (target + 1) // 2
            await message.answer("Сначала подними Городище до ур. {} — тогда «{}» можно будет поднять до ур. {}.".format(needed, b.title, target))
            return
    current = levels.get(b.code, {}).get("target_level")
    if current:
        await message.answer("⏳ {} уже строится до ур. {}.".format(b.title, current))
        return
    costs = cost_for(b, target)
    if not await db.spend_resources(player["vk_id"], costs):
        await message.answer("Не хватает ресурсов: {}.".format(fmt_cost(costs)))
        return
    ready_at = int(time.time()) + build_time_sec(b, target)
    await db.start_construction(player["vk_id"], b.code, target, ready_at)
    await message.answer("🏗 {} строится до ур. {}. Готово через {}.".format(b.title, target, fmt_duration(build_time_sec(b, target))))


async def training_queue_limit(vk_id: int) -> int:
    """Число одновременных очередей найма: 1 + уровень «Войсковой выучки»."""
    learned = await db.get_sciences(vk_id)
    return 1 + sum(1 for c in learned if c.startswith("voysko"))


async def try_hire(message, player, u, count):
    levels = await db.get_levels(player["vk_id"])
    req = levels.get(u.req_building, {}).get("level", 0)
    if req < u.req_level:
        b = BUILDING_BY_CODE.get(u.req_building)
        await message.answer("Нужно здание «{}» ур. {}.".format(b.title if b else u.req_building, u.req_level))
        return
    limit = await training_queue_limit(player["vk_id"])
    active = await db.count_active_trainings(player["vk_id"])
    if active >= limit:
        await message.answer("Все очереди найма заняты ({} из {}). Изучи «Войсковую выучку», чтобы открыть ещё.".format(active, limit))
        return
    count = max(1, min(100, int(count)))
    costs = {k: v * count for k, v in unit_cost(u, player["nation"]).items()}
    if not await db.spend_resources(player["vk_id"], costs):
        await message.answer("Не хватает ресурсов: {}.".format(fmt_cost(costs)))
        return
    speed = train_bonus(levels, u.code)
    ready_at = int(time.time()) + max(1, int(u.train_sec * count * speed))
    await db.start_training(player["vk_id"], u.code, count, ready_at)
    await message.answer("⚔ Найм начат: {} ×{}. Готово через {}.".format(u.title, count, fmt_duration(max(1, ready_at - int(time.time())))))


async def try_dismiss(message, player, code, count):
    """Роспуск войска: снимает воинов со счёта и возвращает 20% затрат на найм."""
    u = UNIT_BY_CODE.get(code)
    if not u:
        await message.answer("Не знаю такого войска.")
        return
    army = await db.get_army(player["vk_id"])
    have = army.get(code, 0)
    if have <= 0:
        await message.answer("У тебя нет «{}» — распускать нечего.".format(u.title), keyboard=kb_army([]))
        await db.set_menu(player["vk_id"], "army")
        return
    count = max(1, min(have, int(count)))
    await db.add_army(player["vk_id"], code, -count)
    refund = {r: int(v * count * 0.2) for r, v in unit_cost(u, player["nation"]).items()}
    refund = {r: v for r, v in refund.items() if v > 0}
    if refund:
        await db.apply_loot(player["vk_id"], refund)
    await message.answer("💸 Распущено: {} ×{}. Возвращено 20% затрат: {}.".format(
        u.title, count, fmt_cost(refund) if refund else "—"))
    await send_army_menu(message, player)



async def try_patrol(message, player, cx, cy):
    levels = await db.get_levels(player["vk_id"])
    guild = levels.get("scout_guild", {}).get("level", 0)
    if guild < 1:
        await message.answer("Патрулирует Гильдия разведчиков — построй её сначала.")
        return
    if await db.get_patrol(player["vk_id"]):
        await message.answer("Разведчики уже в поле.")
        return
    radius = patrol_radius(guild)
    cx = max(0, min(worldmap.SIZE - 1, int(cx)))
    cy = max(0, min(worldmap.SIZE - 1, int(cy)))
    dist = worldmap.distance(player["map_x"], player["map_y"], cx, cy)
    # Охват — количество непересекающихся локаций 10×10 в радиусе:
    # ровно столько же локаций дают курганы при завершении патруля.
    x0 = max(0, cx - radius)
    y0 = max(0, cy - radius)
    x1 = min(worldmap.SIZE - 1, cx + radius)
    y1 = min(worldmap.SIZE - 1, cy + radius)
    locs = len({(lx, ly) for lx in range(x0, x1 + 1, worldmap.LOCATION_SIZE)
                for ly in range(y0, y1 + 1, worldmap.LOCATION_SIZE)})
    from game import scrolls as sc_mod
    speed = await sc_mod.speed_mult(player["vk_id"]) * await march_science_mult(player)
    secs = max(config.PATROL_BASE_TIME, int((config.PATROL_BASE_TIME + config.PATROL_PER_DIST * dist
                                             + config.PATROL_PER_LOCATION * locs) * speed))
    secs = min(secs, config.PATROL_MAX_TIME)
    ready = int(time.time()) + secs
    await db.start_patrol(player["vk_id"], cx, cy, ready)
    await message.answer("👁 Патруль вышел к ({},{}), радиус {} клеток, {} локаций. Вернётся через {}.".format(cx, cy, radius, locs, fmt_duration(secs)))


def recommend_expedition_army(army, tier, storage=None):
    """Состав обычного отряда: минимум бойцов + обоз под максимальную добычу тира.

    Добыча генерируется для каждого ресурса кургана, поэтому максимум равен
    len(loot_res) × loot_max. Носильщиков берём ровно столько, чтобы обоз
    покрыл этот максимум (с учётом вместимости амбаров, если передана).
    """
    from game.kurgans import BASE_CARRY, CARRY_PER_CARRIER
    min_army = getattr(tier, "min_army", 1)
    need = min(min_army, sum(army.get(code, 0) for code in ("melee", "cavalry", "ranged", "flying", "mercenary")))
    max_loot = len(tier.loot_res) * tier.loot_max
    target = min(max_loot, storage) if storage else max_loot
    carry_needed = max(0, (target - BASE_CARRY + CARRY_PER_CARRIER - 1) // CARRY_PER_CARRIER)
    result = {}
    for code in ("melee", "cavalry", "ranged", "mercenary"):
        take = min(army.get(code, 0), max(0, need - sum(result.values())))
        if take: result[code] = take
    if sum(result.values()) < min_army:
        for code, count in army.items():
            if code != "carrier" and code not in result:
                take = min(count, min_army - sum(result.values()))
                if take: result[code] = take
    carriers = min(army.get("carrier", 0), carry_needed)
    if carriers:
        result["carrier"] = carriers
    return result


def select_army(army, requested, include_support=True):
    allowed = {"carrier", "healer", "caster"} if include_support else set()
    allowed |= set(__import__("game.battle", fromlist=["COMBAT_SLOTS"]).COMBAT_SLOTS)
    return {code: min(max(0, int(count)), max(0, int(army.get(code, 0)))) for code, count in requested.items() if code in allowed and min(max(0, int(count)), max(0, int(army.get(code, 0)))) > 0}


async def try_expedition(message, player, tier, dx=None, dy=None, discovery_id=None, selected=None):
    # Контракт: отправленный состав хранится отдельно и возвращается sweeper-ом.
    sent_army = selected or {}
    from game.kurgans import TIERS, carry_capacity
    army = await db.get_army(player["vk_id"])
    levels = await db.get_levels(player["vk_id"])
    storage = storage_cap(levels.get("kleti", {}).get("level", 0))
    tier_cfg = tier if hasattr(tier, "min_army") else next((t for t in TIERS if t.tier == int(tier)), TIERS[0])
    sent = select_army(army, selected, True) if selected else recommend_expedition_army(army, tier_cfg, storage)
    if selected and not sent:
        await message.answer("В выбранном составе нет доступных воинов.")
        return
    combat = sum(v for k, v in sent.items() if k != "carrier")
    if combat < tier_cfg.min_army:
        await message.answer("Слишком мало воинов для такого похода: нужно хотя бы {}.".format(tier_cfg.min_army))
        return
    if sum(sent.values()) > sum(army.values()):
        await message.answer("Не удалось сформировать отряд: в городе недостаточно войска.")
        return
    remaining = {code: army.get(code, 0) - sent.get(code, 0) for code in army}
    remain_txt = ", ".join("{} ×{}".format(UNIT_BY_CODE[k].title, v) for k, v in remaining.items() if v > 0) if any(remaining.values()) else "ничего — город остался без войска"
    x = int(dx if dx is not None else player["map_x"])
    y = int(dy if dy is not None else player["map_y"])
    dist = worldmap.distance(player["map_x"], player["map_y"], x, y)
    from game import scrolls as sc_mod
    speed = await sc_mod.speed_mult(player["vk_id"]) * await march_science_mult(player)
    dur = worldmap.travel_seconds(player["map_x"], player["map_y"], x, y, config.MARCH_BASE_EXPEDITION, config.MARCH_PER_DIST_EXPEDITION, speed)
    try:
        await db.start_expedition(player["vk_id"], tier_cfg.tier, int(time.time()) + dur, army=sent, x=x, y=y)
        for slot, count in sent.items():
            await db.add_army(player["vk_id"], slot, -count)
    except Exception as exc:
        log.exception("expedition start failed: %s", exc)
        await message.answer("Не удалось отправить экспедицию: войско сохранено. Попробуй ещё раз.")
        return
    # Курган разграблен: убираем его из разведанных, чтобы нельзя было
    # отправлять на него бесконечные атаки.
    if discovery_id:
        try:
            await db.delete_discovery(discovery_id)
        except Exception as exc:
            log.warning("discovery cleanup failed: %s", exc)
    await message.answer("🚩 Отряд выступил к кургану ({},{}): {}.\n🏠 В городе осталось: {}.\nПуть займёт {}.".format(x, y, ", ".join("{} ×{}".format(UNIT_BY_CODE[k].title, v) for k, v in sent.items()), remain_txt, fmt_duration(dur)))
    # Автоматический возврат туда, откуда открыта карточка кургана:
    # из «Курганов» — на список доступных курганов, с карты — на тот же кадр.
    menu = player.get("menu") or ""
    if menu.startswith("kurgan:"):
        if ":kurgans" in menu:
            await send_kurgans_menu(message, player)
        elif ":map" in menu:
            await _back_to_map(message, player, menu, prefix="kurgan:")


async def show_kurgan_card(message, player, x, y, back="map"):
    discoveries = await db.get_discoveries(player["vk_id"])
    d = next((row for row in discoveries if row["x"] == int(x) and row["y"] == int(y)), None)
    if not d:
        await message.answer("Курган не найден среди разведанных. Отправь патруль.")
        return
    from game.kurgans import TIERS, carry_capacity
    tier = next((t for t in TIERS if t.tier == d["tier"]), TIERS[0])
    army = await db.get_army(player["vk_id"])
    levels = await db.get_levels(player["vk_id"])
    storage = storage_cap(levels.get("kleti", {}).get("level", 0))
    rec = recommend_expedition_army(army, tier, storage)
    rec_txt = ", ".join("{} ×{}".format(UNIT_BY_CODE[k].title, v) for k, v in rec.items()) if rec else "нет доступного войска"
    text = ["⛏ {} ({},{})".format(tier.title, x, y), tier.desc, "🛡 Охрана: дикое племя", "Минимум воинов: {}".format(tier.min_army), "Рекомендуемый отряд: {}".format(rec_txt), "Грузоподъёмность: {}".format(carry_capacity(rec))]
    keyboard = Keyboard().row().add(Text("🚩 Отправить отряд {} {}".format(x, y))).add(Text("⚔ Всей армией {} {}".format(x, y))).row().add(Text("Назад"))
    await message.answer("\n".join(text), keyboard=keyboard.get_json())
    # Источник открытия карточки: список курганов или карта.
    vp = _menu_map_viewport(player)
    await db.set_menu(player["vk_id"], "kurgan:{}:{}:{}{}".format(x, y, back if back == "kurgans" else "map", ":map={}:{}".format(*vp) if vp else ""))


async def send_kurgans_menu(message, player):
    discoveries = await db.get_discoveries(player["vk_id"])
    from game.kurgans import TIERS
    lines = ["⛏ Курганы — разведано: {}".format(len(discoveries))]
    for i, d in enumerate(discoveries, 1):
        tier = next((t for t in TIERS if t.tier == d["tier"]), TIERS[0])
        lines.append("{}. {} ур.{} ({}, {})".format(i, tier.title, d["tier"], d["x"], d["y"]))
    keyboard = Keyboard()
    # VK ограничивает клавиатуру 10 строками; список остаётся компактным,
    # а полный доступ к точке сохраняется через «курган X Y».
    for index, d in enumerate(discoveries[:7], 1):
        tier = next((t for t in TIERS if t.tier == d["tier"]), TIERS[0])
        keyboard.row().add(Text("{} ⛏ {} ур.{} ({};{})".format(index, tier.title, d["tier"], d["x"], d["y"])))
    keyboard.row().add(Text("🔍 Исследовать")).add(Text("Назад"))
    await message.answer("\n".join(lines) if discoveries else "Пока курганы не найдены. Нажми «Исследовать» на карте.", keyboard=keyboard.get_json())
    await db.set_menu(player["vk_id"], "kurgans")


async def maybe_expedition_report(message, ev):
    if ev and ev.get("expedition"):
        from game.kurgans import format_report
        await message.answer(format_report(ev["expedition"]))


async def march_science_mult(player):
    learned = await db.get_sciences(player["vk_id"])
    return __import__("game.sciences", fromlist=["march_multiplier"]).march_multiplier(learned)


# --- Estate and player interaction ---
async def handle_estate_card(message, player, x, y):
    estate = await db.get_estate_at(int(x), int(y))
    if not estate:
        await message.answer("Владение исчезло или уже захвачено.")
        return
    from game.estates import TYPE_BY_CODE, estate_income
    typ = TYPE_BY_CODE.get(estate.get("type"))
    if not typ:
        await message.answer("Это владение имеет неизвестный тип.")
        return
    garrisons = await db.get_garrisons_at(int(x), int(y))
    total_g = sum(sum(g.get("army", {}).values()) for g in garrisons)
    owner = estate.get("vk_id")
    guard_txt = "🛡 Охрана: дикая ватага ({} воинов)".format(total_g) if not owner else "🛡 Гарнизон: {} воинов".format(total_g)
    lines = ["🏞 {} · уровень {}".format(typ.title, estate.get("tier", 1)), "📍 Координаты: ({}; {})".format(x, y), typ.desc, "💰 Доход: {} +{}/ч".format(RES_TITLES.get(typ.resource, typ.resource), typ.prod_per_tier * estate.get("tier", 1)), guard_txt]
    if owner: lines.append("👑 Владелец: {}".format("ты" if int(owner) == int(player["vk_id"]) else "другой игрок"))
    else: lines.append("👑 Владелец: никто")
    kb = Keyboard()
    if owner is None:
        kb.row().add(Text("⚔ Захватить владение {} {}".format(x, y)))
    elif int(owner) == int(player["vk_id"]):
        kb.row().add(Text("🛡 Отправить гарнизон {} {}".format(x, y)))
        kb.add(Text("🏠 Вернуть гарнизон"))
        kb.row().add(Text("🛡 Гарнизон всей армией {} {}".format(x, y)))
    else:
        kb.row().add(Text("⚔ Атаковать владение {} {}".format(x, y)))
    kb.row().add(Text("Назад"))
    await message.answer("\n".join(lines), keyboard=kb.get_json())
    vp = _menu_map_viewport(player)
    await db.set_menu(player["vk_id"], "estate:{}:{}{}".format(x, y, ":map={}:{}".format(*vp) if vp else ""))


async def show_estate_capture_planner(message, player, x, y):
    """Экран выбора состава для захвата владения."""
    estate = await db.get_estate_at(int(x), int(y))
    if not estate:
        await message.answer("Владение исчезло или уже захвачено.")
        return
    from game.estates import TYPE_BY_CODE
    typ = TYPE_BY_CODE.get(estate.get("type"))
    if not typ:
        await message.answer("Это владение имеет неизвестный тип.")
        return
    owner = estate.get("vk_id")
    if owner and int(owner) == int(player["vk_id"]):
        await message.answer("Это уже твоё владение.")
        return
    garrisons = await db.get_garrisons_at(int(x), int(y))
    total_g = sum(sum(g.get("army", {}).values()) for g in garrisons)
    owner_txt = "никто" if not owner else "другой игрок"
    lines = [
        "⚔ Захват владения — {} · ур.{}".format(typ.title, estate.get("tier", 1)),
        "📍 Координаты: ({}; {})".format(x, y),
        "💰 Доход: {} +{}/ч".format(RES_TITLES.get(typ.resource, typ.resource), typ.prod_per_tier * estate.get("tier", 1)),
        "🛡 Гарнизон: {} воинов · 👑 Владелец: {}".format(total_g, owner_txt),
        "",
        "Выбери состав похода:",
        "• «владение захват {} {} пехота 10 обозники 2» — выбранный отряд".format(x, y),
        "• «владение захват {} {} всей армией» — вся армия".format(x, y),
    ]
    kb = Keyboard().row().add(Text("⚔ Захватить всей армией {} {}".format(x, y))).row().add(Text("Назад"))
    await message.answer("\n".join(lines), keyboard=kb.get_json())
    vp = _menu_map_viewport(player)
    await db.set_menu(player["vk_id"], "estatecap:{}:{}{}".format(x, y, ":map={}:{}".format(*vp) if vp else ""))


async def handle_estate_capture(message, player, x, y, full=False, selected=None):
    estate = await db.get_estate_at(int(x), int(y))
    if not estate:
        await message.answer("Владение исчезло или уже захвачено.")
        return
    if estate.get("vk_id") and int(estate["vk_id"]) == int(player["vk_id"]):
        await message.answer("Это уже твоё владение.")
        return
    # Владения союзной братчины неприкосновенны, как и их города.
    if estate.get("vk_id"):
        pclan = await db.get_member_clan(player["vk_id"])
        tclan = await db.get_member_clan(estate["vk_id"])
        if pclan and tclan and int(pclan["id"]) != int(tclan["id"]):
            rel = await db.get_diplomacy(pclan["id"], tclan["id"])
            if rel and rel["kind"] == "alliance":
                await message.answer("🤝 Это владение союзной братчины — захватывать нельзя.")
                return
    if not full and selected is None:
        await show_estate_capture_planner(message, player, x, y)
        return
    army = await db.get_army(player["vk_id"])
    busy = await db.get_army_busy(player["vk_id"])
    free = {s: max(0, army.get(s, 0) - busy.get(s, 0)) for s in army}
    free = {s: c for s, c in free.items() if c > 0}
    sent = dict(free) if full else select_army(free, selected or {}, True)
    combat = {k: v for k, v in sent.items() if k != "carrier" and v > 0}
    if not combat:
        if not any(free.values()):
            await message.answer("Всё войско уже в походе. Дождись возвращения.")
        else:
            await message.answer("В городе нет свободных боевых воинов для захвата.")
        return
    for slot, count in sent.items(): await db.add_army(player["vk_id"], slot, -count)
    from game.worldmap import distance, travel_seconds
    dist = distance(player["map_x"], player["map_y"], x, y)
    dur = travel_seconds(player["map_x"], player["map_y"], x, y, config.MARCH_BASE_ATTACK, config.MARCH_PER_DIST_ATTACK)
    try:
        await db.start_march(player["vk_id"], int(x), int(y), sent, int(time.time()) + dur, kind="estate_capture")
    except Exception:
        for slot, count in sent.items(): await db.add_army(player["vk_id"], slot, count)
        await message.answer("Не удалось отправить поход: войско возвращено.")
        return
    from game.estates import TYPE_BY_CODE as _TBC
    _t = _TBC.get(estate.get("type"))
    _title = _t.title if _t else estate.get("type", "владение")
    remain = {code: army.get(code, 0) - sent.get(code, 0) for code in army}
    remain_txt = ", ".join("{} ×{}".format(UNIT_BY_CODE[k].title, v) for k, v in remain.items() if v > 0) if any(remain.values()) else "город остался без войска"
    await message.answer("⚔ Отряд выступил на захват владения «{}» ({}, {}).\nСостав: {}.\n🏠 В городе осталось: {}.\nВ пути {}. Владение захвачено после прибытия и боя.".format(_title, x, y, ", ".join("{} ×{}".format(UNIT_BY_CODE[k].title, v) for k, v in sent.items()), remain_txt, fmt_duration(dur)))


async def handle_estate_garrison(message, player, x, y, full=False, selected=None):
    estate = await db.get_estate_at(int(x), int(y))
    if not estate or int(estate.get("vk_id") or -1) != int(player["vk_id"]):
        await message.answer("Это не твоё владение или оно исчезло.")
        return
    army = await db.get_army(player["vk_id"])
    if selected is None and not full:
        combat, support = split_army_local(army)
        suggested = {}
        for slot, count in combat.items():
            if count > 0:
                suggested[slot] = max(1, count // 2)
        if support.get("carrier", 0):
            suggested["carrier"] = min(support["carrier"], 5)
        kb = Keyboard().row().add(Text("🛡 Гарнизон всей армией {} {}".format(x, y)))
        kb.row().add(Text("Назад"))
        await message.answer(
            "🛡 Выбери состав гарнизона командой:\n«гарнизон {} {} пехота 10 обозники 2»\n"
            "или нажми «гарнизон всей армией {} {}».".format(x, y, x, y),
            keyboard=kb.get_json())
        vp = _menu_map_viewport(player)
        await db.set_menu(player["vk_id"], "estate_garrison:{}:{}{}".format(x, y, ":map={}:{}".format(*vp) if vp else ""))
        return
    busy = await db.get_army_busy(player["vk_id"])
    free = {s: max(0, army.get(s, 0) - busy.get(s, 0)) for s in army}
    free = {s: c for s, c in free.items() if c > 0}
    sent = dict(free) if full else select_army(free, selected or {}, True)
    if not sent:
        await message.answer("Нет свободного войска для гарнизона — всё уже в походе.")
        return
    for slot, count in sent.items(): await db.add_army(player["vk_id"], slot, -count)
    from game.worldmap import distance, travel_seconds
    dist = distance(player["map_x"], player["map_y"], x, y)
    dur = travel_seconds(player["map_x"], player["map_y"], x, y, config.MARCH_BASE_REINFORCE, config.MARCH_PER_DIST_REINFORCE)
    try:
        await db.start_march(player["vk_id"], int(x), int(y), sent, int(time.time()) + dur, kind="estate_garrison")
    except Exception:
        for slot, count in sent.items(): await db.add_army(player["vk_id"], slot, count)
        await message.answer("Не удалось отправить гарнизон: войско возвращено.")
        return
    await message.answer("🛡 Гарнизон выступил к владению ({},{}). Состав: {}. Путь {}.".format(x, y, ", ".join("{} ×{}".format(UNIT_BY_CODE[k].title, v) for k, v in sent.items()), fmt_duration(dur)))


async def handle_estate_garrison_return(message, player):
    garrisons = await db.get_own_garrisons(player["vk_id"])
    if not garrisons:
        await message.answer("Твоих гарнизонов нет.")
        return
    total = 0
    for g in garrisons:
        army = g.get("army", {})
        for slot, count in army.items(): await db.add_army(player["vk_id"], slot, count)
        await db.delete_garrison(g["id"])
        total += sum(army.values())
    await message.answer("🏠 Гарнизоны возвращены: {} воинов.".format(total))


async def send_estates_menu(message, player):
    from game.estates import TYPE_BY_CODE, estate_income
    estates = await db.get_estates(player["vk_id"])
    income = estate_income(estates)
    lines = ["🏞 Внешние владения — {}".format(city_of(player)), "Доход владений:"]
    lines.extend("  {} +{}/ч".format(RES_TITLES.get(r, r), v) for r, v in income.items())
    now = int(time.time())
    for i, e in enumerate(estates, 1):
        typ = TYPE_BY_CODE.get(e.get("type"))
        left = max(0, int((e.get("expires_at") or now) - now))
        garrison = sum(sum(g["army"].values()) for g in await db.get_garrisons_at(e["x"], e["y"]) if g["owner_vk_id"] == player["vk_id"])
        lines.append("\n{}. {} · ур.{}".format(i, typ.title if typ else e.get("type"), e.get("tier", 1)))
        lines.append("   📍 ({}, {}) · ⏳ {}".format(e.get("x"), e.get("y"), fmt_duration(left)))
        lines.append("   💰 {} +{}/ч · 🛡 Гарнизон: {}".format(RES_TITLES.get(typ.resource, typ.resource) if typ else "ресурс", typ.prod_per_tier * e.get("tier", 1) if typ else 0, garrison))
    if not estates: lines.append("Пока никаких внешних владений нет.")
    lines.append("\nОткрой владение на карте, чтобы отправить или вернуть гарнизон.")
    await message.answer("\n".join(lines), keyboard=kb_main())
    await db.set_menu(player["vk_id"], "estates")


async def try_research(message, player, code):
    sci = SCIENCE_BY_CODE.get(code)
    if not sci:
        await message.answer("Нет такого исследования.")
        return
    done = await db.get_sciences(player["vk_id"])
    if code in done:
        await message.answer("«{}» уже изучено.".format(sci.title))
        return
    levels = await db.get_levels(player["vk_id"])
    if levels.get("kapishche", {}).get("level", 0) < 1:
        await message.answer("Сначала построй Капище.")
        return
    if await db.get_research(player["vk_id"]):
        await message.answer("Исследование уже идёт.")
        return
    if not await db.spend_science_points(player["vk_id"], sci.sp):
        await message.answer("Не хватает очков науки.")
        return
    if sci.cost and not await db.spend_resources(player["vk_id"], sci.cost):
        await db.add_science_points(player["vk_id"], sci.sp)
        await message.answer("Не хватает ресурсов: {}.".format(fmt_cost(sci.cost)))
        return
    await db.start_research(player["vk_id"], code, int(time.time()) + sci.sec)
    await message.answer("📜 Начато исследование «{}». Завершится через {}.".format(sci.title, fmt_duration(sci.sec)))


# --- Navigation and command routing ---
def _menu_map_viewport(player):
    """Вернуть (bx0, by0) открытого кадра карты, если он известен из меню."""
    menu = player.get("menu") or ""
    if ":map=" in menu:
        mpart = menu.split(":map=", 1)[1].split(":")
        if len(mpart) == 2 and mpart[0].isdigit() and mpart[1].isdigit():
            return (int(mpart[0]), int(mpart[1]))
    if menu.startswith("map:"):
        parts = menu.split(":")
        if len(parts) == 3 and parts[1].isdigit() and parts[2].isdigit():
            return (int(parts[1]), int(parts[2]))
    return None


async def _back_to_map(message, player, menu, prefix):
    """«Назад» с карточки объекта — вернуть тот же кадр карты, откуда открыли."""
    rest = menu[len(prefix):]
    vp = None
    if ":map=" in rest:
        try:
            _, mpart = rest.split(":map=", 1)
            bx, by = (int(v) for v in mpart.split(":"))
            vp = (bx, by)
        except ValueError:
            vp = None
    if vp:
        await send_map(message, player, vp[0] + 5, vp[1] + 5)
    else:
        await send_map(message, player)


async def show_main_menu(message, player):
    player = _as_dict(player)
    await db.set_menu(message.from_id, "main")
    await send_profile(message, player)


async def handle_navigation_command(message, player, command):
    command = norm(command)
    if command == "меню":
        await message.answer("📋 Меню", keyboard=kb_menu())
        await db.set_menu(player["vk_id"], "menu")
        return True
    if command == "главная":
        await show_main_menu(message, player)
        return True
    if command == "назад":
        menu = player.get("menu") or "main"
        if menu.startswith("dismiss:"):
            # Запрос количества при роспуске: назад на экран Армии.
            await send_army_menu(message, player)
            return True
        if menu.startswith("input:"):
            kind = menu.split(":", 1)[1]
            if kind == "clan_name":
                await send_clan_menu(message, player)
            elif kind == "city_name":
                await message.answer("⚙ Настройки", keyboard=kb_settings())
                await db.set_menu(player["vk_id"], "settings")
            else:
                await show_main_menu(message, player)
            return True
        if menu == "main" or menu.startswith("map:"):
            await show_main_menu(message, player)
        elif menu.startswith("kurgan:"):
            # Карточка кургана: вернуться туда, откуда она открыта.
            if ":kurgans" in menu:
                await send_kurgans_menu(message, player)
            elif ":map=" in menu:
                mpart = menu.split(":map=", 1)[1].split(":")
                await send_map(message, player, int(mpart[0]) + 5, int(mpart[1]) + 5)
            else:
                await send_map(message, player)
        elif menu.startswith("camp:"):
            # Карточка лагеря: назад на карту (тот же кадр).
            await _back_to_map(message, player, menu, prefix="camp:")
        elif menu.startswith("estatecap:"):
            # Планировщик захвата владения: назад к карточке владения.
            rest = menu[len("estatecap:"):].split(":map=", 1)[0]
            x, y = (int(v) for v in rest.split(":"))
            await handle_estate_card(message, player, x, y)
        elif menu.startswith("estate_garrison:"):
            # Состав гарнизона: назад к карточке владения.
            rest = menu[len("estate_garrison:"):].split(":map=", 1)[0]
            x, y = (int(v) for v in rest.split(":"))
            await handle_estate_card(message, player, x, y)
        elif menu.startswith("estate:"):
            # Карточка владения: назад на карту (тот же кадр).
            await _back_to_map(message, player, menu, prefix="estate:")
        elif menu.startswith("city:"):
            # Карточка города: назад на карту (тот же кадр), а не в себя же.
            await _back_to_map(message, player, menu, prefix="city:")
        elif menu.startswith("attackcompose:"):
            # Состав похода: назад к выбору вида похода.
            _m = menu.split(":")
            await show_attack_planner(message, player, int(_m[1]), int(_m[2]))
        elif menu.startswith("attackplan:"):
            # Выбор вида похода: назад к карточке города.
            _m = menu.split(":")
            await show_city_card(message, player, int(_m[1]), int(_m[2]))
        elif menu.startswith("reinforce:"):
            # Состав подмоги: назад к карточке города.
            _m = menu.split(":")
            await show_city_card(message, player, int(_m[1]), int(_m[2]))
        elif menu == "kurgans":
            await send_map(message, player)
        elif menu.startswith("unit:"):
            await send_army_menu(message, player)
        elif menu.startswith("building:"):
            # Вернуться в категорию строительства, из которой открыто здание.
            cat = menu.split(":cat=", 1)[1] if ":cat=" in menu else None
            if cat:
                await send_build_category(message, player, cat)
            else:
                await send_construction_categories(message, player)
        elif menu.startswith("constr_cat"):
            # Список зданий категории: назад к разделам строительства.
            await send_construction_categories(message, player)
        elif menu == "build":
            # Разделы строительства: назад на главный экран.
            await show_main_menu(message, player)
        elif menu.startswith("history:"):
            # Полный отчёт записи: назад к «Вестям».
            await send_notifications_menu(message, player)
        elif menu in ("army", "research", "market", "estates", "tasks"):
            await show_main_menu(message, player)
        elif menu == "settings":
            # Настройки: назад на главный экран.
            await show_main_menu(message, player)
        elif menu == "notifications":
            # «Вести» открыты из «📋 Меню»: назад ведём туда, а не в сами себя.
            await message.answer("📋 Меню", keyboard=kb_menu())
            await db.set_menu(player["vk_id"], "menu")
        elif menu == "menu":
            await show_main_menu(message, player)
        elif menu.startswith("clan"):
            if menu == "clan:main":
                # Главное меню братчины: назад в «📋 Меню».
                await message.answer("📋 Меню", keyboard=kb_menu())
                await db.set_menu(player["vk_id"], "menu")
            else:
                # Подменю братчины (казна, участники, дипломатия, сбор):
                # назад в главное меню братчины.
                await send_clan_menu(message, player)
        elif menu.startswith("restart:"):
            # Подтверждение перезапуска: назад в «Настройки».
            await message.answer("⚙ Настройки\n\nПереименовать город: «переименовать <название>»\nПеренести город: «перенести X Y» — 15 серебра", keyboard=kb_settings())
            await db.set_menu(player["vk_id"], "settings")
        else:
            await message.answer("📋 Меню", keyboard=kb_menu())
            await db.set_menu(player["vk_id"], "menu")
        return True
    if command == "карта":
        player = await ensure_coords(_as_dict(player))
        menu = player.get("menu", "")
        if menu.startswith("map:"):
            parts = menu.split(":")
            if len(parts) == 3:
                await send_map(message, player, int(parts[1]) + 5, int(parts[2]) + 5)
            else:
                await send_map(message, player)
        else:
            await send_map(message, player)
        return True
    if command in ("исследовать", "🔍 исследовать"):
        player = await ensure_coords(_as_dict(player))
        await try_patrol(message, player, player["map_x"], player["map_y"])
        return True
    if command == "домой":
        player = await ensure_coords(_as_dict(player))
        await send_map(message, player, player["map_x"], player["map_y"])
        return True
    if command in ("карта влево", "карта вправо", "карта вверх", "карта вниз"):
        command = command.split()[1]
    if command in ("влево", "вправо", "вверх", "вниз"):
        menu = player.get("menu", "")
        if not menu.startswith("map:"):
            await message.answer("Сначала открой «Карту».")
            return True
        _, xs, ys = menu.split(":")
        x, y = int(xs), int(ys)
        dx = -10 if command == "влево" else 10 if command == "вправо" else 0
        dy = -10 if command == "вверх" else 10 if command == "вниз" else 0
        await send_map(message, player, x + dx + 5, y + dy + 5)
        return True
    if command == "рынок": await send_market_menu(message, player); return True
    if command in ("свитки", "📜 свитки"):
        fresh = player
        await send_scrolls_menu(message, fresh); return True
    if command in ("курганы", "⛏ курганы"):
        await send_kurgans_menu(message, player); return True
    if command == "достижения": await send_achievements_menu(message, player); return True
    if command == "братчина": await handle_clan(message, player, command); return True
    if command == "исследования": await send_science_menu(message, player); return True
    if command in ("текущие дела", "⏳ текущие дела", "город"):
        if command == "город":
            await show_main_menu(message, player)
        else:
            await send_tasks_menu(message, player)
        return True
    if command == "вести": await send_notifications_menu(message, player); return True
    if command == "строительство": await send_construction_categories(message, player); return True
    if command in ("здания",): await send_buildings_list(message, player); return True
    if command == "армия": await send_army_menu(message, player); return True
    if command in ("владения", "экспансия"): await send_estates_menu(message, player); return True
    if command in ("списки",):
        await message.answer(await top_players(), keyboard=kb_menu()); return True
    if command == "инфо": await message.answer(INFO_TEXT, keyboard=kb_menu()); return True
    if command == "настройки":
        await message.answer("⚙ Настройки\n\nПереименовать город: «переименовать <название>»\nПеренести город: «перенести X Y» — 15 серебра", keyboard=kb_settings()); await db.set_menu(player["vk_id"], "settings"); return True
    if command == "начать заново подтвердить":
        await do_restart(message, player, confirm=True); return True
    if command == "начать заново":
        await do_restart(message, player); return True
    return False


async def menu_select(message, player, n):
    menu = player.get("menu") or "main"
    n = int(n)
    if menu == "build":
        cats = list(CATEGORIES)
        if 1 <= n <= len(cats): await send_build_category(message, player, cats[n - 1])
        else: await message.answer("Выбери раздел цифрой от 1 до {}.".format(len(cats)))
        return
    if menu.startswith("constr_cat:"):
        cat = menu.split(":", 2)[1]
        codes = CATEGORIES.get(cat, {}).get("codes", [])
        if 1 <= n <= len(codes): await send_building_detail(message, player, codes[n - 1], cat=cat)
        else: await message.answer("Выбери здание цифрой от 1 до {}.".format(len(codes)))
        return
    if menu == "army":
        if 1 <= n <= len(UNITS): await send_unit_card(message, player, UNITS[n - 1].code)
        else: await message.answer("Выбери номер войска от 1 до {}.".format(len(UNITS)))
        return
    if menu.startswith("unit:"):
        code = menu.split(":", 1)[1]
        unit = UNIT_BY_CODE.get(code)
        if unit and n in (1, 5, 10): await try_hire(message, player, unit, n)
        else: await message.answer("Выбери количество: 1, 5 или 10.")
        return
    if menu == "research":
        done = await db.get_sciences(player["vk_id"])
        available = [s for s in SCIENCES if s.code not in done]
        if 1 <= n <= len(available): await try_research(message, player, available[n - 1].code)
        else: await message.answer("Выбери технологию цифрой от 1 до {}.".format(len(available)))
        return
    if menu == "kurgans":
        ds = await db.get_discoveries(player["vk_id"])
        if 1 <= n <= len(ds): await show_kurgan_card(message, player, ds[n - 1]["x"], ds[n - 1]["y"], back="kurgans")
        else: await message.answer("Выбери номер кургана из списка.")
        return
    if menu == "scrolls":
        from game.scrolls import SCROLLS
        if 1 <= n <= len(SCROLLS): await try_buy_scroll(message, player, SCROLLS[n - 1])
        else: await message.answer("Выбери свиток цифрой от 1 до {}.".format(len(SCROLLS)))
        return


async def _settle_new(message, player, x, y):
    vk = player["vk_id"]
    if not (0 <= x < worldmap.SIZE and 0 <= y < worldmap.SIZE):
        await message.answer("Точка вне мира (мир {}×{}). Выбери координаты внутри матрицы.".format(worldmap.SIZE, worldmap.SIZE))
        return
    if await db.get_city_at(x, y):
        await message.answer("Там уже чужое городище — выбери другое место.")
        return
    await db.set_coords(vk, x, y)
    await _welcome_start(message, player)


async def _welcome_start(message, player):
    vk = player["vk_id"]
    fresh = await db.get_player(vk)
    await message.answer(
        "🏰 Ты основал городище в ({};{}).\n\n"
        "Дальше: построй «🏭 Гильдию разведчиков» в Строительстве, затем "
        "исследуй округу на карте и найди свои первые курганы. Удачи!"
        .format(fresh["map_x"], fresh["map_y"]),
        keyboard=kb_main())
    await db.set_menu(vk, "main")


async def do_restart(message, player, confirm=False):
    vk = player["vk_id"]
    if not confirm:
        kb = Keyboard(inline=True)
        kb.row().add(Text("✅ Да, начать заново"))
        kb.row().add(Text("Назад"))
        await message.answer(
            "💥 Начать игру заново?\n\n"
            "Город, войско, ресурсы, науки, владения и весь прогресс будут "
            "безвозвратно стёрты. Ты начнёшь с нуля, выбрав новое место.",
            keyboard=kb.get_json())
        await db.set_menu(vk, "restart:confirm")
        return
    await db.reset_player(vk)
    await db.create_player(vk, "Игрок", "polyane")
    x, y = worldmap.random_free_coords(await db.get_all_city_coords())
    await db.set_coords(vk, x, y)
    await _welcome_start(message, player)


async def route_message(message):
    raw = (message.text or "").strip()
    command = norm(raw)
    if not raw: return
    if command and command[0].isdigit():
        match = re.match(r"^(\d+)(?:\s|$)", command)
        if match: command = match.group(1)
    vk_id = int(message.from_id)
    player = await db.get_player(vk_id)
    if player is None:
        if command in ("старт", "начать"):
            await db.create_player(vk_id, "Игрок", "polyane")
            await db.set_menu(vk_id, "start")
            await message.answer(
                "🏰 Добро пожаловать в «Племена Руси»!\n\n"
                "Выбери место для городища:\n"
                "• напиши координаты текстом — например «67 69»;\n"
                "• или напиши «дальше», и я подберу свободное место.")
        else:
            await message.answer("Ты ещё не начал игру. Напиши «старт».")
        return
    if player is not None and (player["map_x"] is None or player["map_y"] is None):
        spot = re.match(r"^\s*(\d{1,3})\s+(\d{1,3})\s*$", raw)
        if spot:
            await _settle_new(message, player, int(spot.group(1)), int(spot.group(2)))
            return
        if command in ("дальше", "случайно"):
            x, y = worldmap.random_free_coords(await db.get_all_city_coords())
            await db.set_coords(vk_id, x, y)
            await _welcome_start(message, player)
            return
        await message.answer("Выбери место: напиши координаты, например «67 69», или «дальше».")
        return
    fresh, ev = await tick.collect(_as_dict(player))
    player = _as_dict(fresh)
    # «все» — ответ на вопрос «Сколько распустить?» (кнопка в kb_dismiss).
    if command == "все":
        menu = str(player.get("menu") or "")
        if menu.startswith("dismiss:"):
            u = UNIT_BY_CODE.get(menu.split(":", 1)[1])
            if u:
                await try_dismiss(message, player, u.code, 10 ** 9)
                return
        await message.answer("Распустить войско можно с экрана «Армии»: кнопка «💸 Распустить <род>» или команда «распустить <род> <число>».")
        return
    if command in TOP_LEVEL_COMMANDS or command in MENU_ALIASES or command.startswith("⛏ ") or command in ("исследовать", "курганы"):
        if player and await handle_navigation_command(message, player, raw): return
    # Имя братчины вводится отдельным сообщением после кнопки «Создать братчину».
    if player.get("menu") in ("clan:create", "input:clan_name"):
        await _try_create_clan(message, player, raw)
        return
    if player.get("menu") == "input:city_name":
        await db.set_city_name(vk_id, raw[:40])
        await message.answer("✏ Городище переименовано в «{}».".format(raw[:40]), keyboard=kb_main())
        await db.set_menu(vk_id, "main")
        return
    # Роспуск войска: игрок вводит количество после кнопки «💸 Распустить <род>».
    if player.get("menu") and str(player["menu"]).startswith("dismiss:"):
        code = str(player["menu"]).split(":", 1)[1]
        u = UNIT_BY_CODE.get(code)
        if not u:
            await db.set_menu(vk_id, "army")
            return
        if command.isdigit() and int(command) > 0:
            await try_dismiss(message, player, u.code, int(command))
        else:
            await message.answer("Сколько «{}» распустить? Введи число или «все».".format(u.title), keyboard=kb_dismiss())
        return
    if command.startswith("🏗 улучшить ") or command.startswith("🧱 снести "):
        parts = command.split()
        action = "улучшить" if parts[0] == "🏗" else "снести"
        label = " ".join(parts[2:])
        building = BUILDING_BY_CODE.get(label) or BUILDING_BY_TITLE.get(label)
        if not building:
            await message.answer("Здание не найдено.")
        elif action == "улучшить":
            # Улучшение доступно всем зданиям, включая Городище.
            await try_build(message, player, building)
        elif building.code == "gorodishe":
            await message.answer("Городище нельзя снести.")
        else:
            result = await db.demolish_building(player["vk_id"], building.code)
            if result:
                await message.answer("🧱 Здание снесено. Возвращено: {}.".format(fmt_cost(result[0])))
            else:
                await message.answer("Это здание нельзя снести.")
        return
    if command.isdigit():
        await menu_select(message, player, int(command))
        return
    if player.get("menu") == "kurgans" and command.startswith("⛏ "):
        try:
            button_parts = command.split()
            coords = button_parts[-1].strip("()") if ";" in button_parts[-1] else "{};{}".format(button_parts[-2], button_parts[-1])
            bx, by = (int(v.strip("(;")) for v in coords.split(";"))
            await show_kurgan_card(message, player, bx, by, back="kurgans")
        except (ValueError, IndexError):
            await message.answer("Формат кнопки кургана не распознан.")
        return
    parts = command.split()
    if parts and parts[0] in ("карта", "разведка", "атака", "курган") and len(parts) >= 3:
        try: x, y = int(parts[-2]), int(parts[-1])
        except ValueError: await message.answer("Формат: команда X Y"); return
        if parts[0] == "карта": await send_map(message, player, x, y)
        elif parts[0] == "разведка": await try_scout(message, player, x, y)
        elif parts[0] == "атака": await show_attack_planner(message, player, x, y)
        else: await show_kurgan_card(message, player, x, y)
        return
    if command.startswith("🏹 вылазка всей армией "):
        try: await try_sortie(message, player, int(parts[-2]), int(parts[-1]), full=True)
        except (ValueError, IndexError): await message.answer("Формат: «вылазка X Y всей армией».")
        return
    if command.startswith("🏹 вылазка "):
        try: await try_sortie(message, player, int(parts[-2]), int(parts[-1]))
        except (ValueError, IndexError): await message.answer("Формат: «вылазка X Y».")
        return
    if command.startswith("🕊 деблокада всей армией "):
        try: await try_relief(message, player, int(parts[-2]), int(parts[-1]), full=True)
        except (ValueError, IndexError): await message.answer("Формат: «деблокада X Y всей армией».")
        return
    if command.startswith("🕊 деблокада "):
        try: await try_relief(message, player, int(parts[-2]), int(parts[-1]))
        except (ValueError, IndexError): await message.answer("Формат: «деблокада X Y».")
        return
    if command.startswith("🏳 снять осаду "):
        try:
            await lift_siege(message, player, int(parts[-2]), int(parts[-1]))
        except (ValueError, IndexError):
            await message.answer("Формат: «снять осаду X Y».")
        return
    if command.startswith("⏳ текущие дела"): await send_tasks_menu(message, player); return
    if command.startswith("⛏ курган") or (player.get("menu") == "kurgans" and "⛏" in command):
        try:
            coord = parts[-1].strip("()") if ";" in parts[-1] else "{};{}".format(parts[-2], parts[-1])
            x, y = (int(v.strip("(;")) for v in coord.split(";"))
            await show_kurgan_card(message, player, x, y, back="kurgans" if player.get("menu") == "kurgans" else "map")
        except (ValueError, IndexError):
            await message.answer("Формат кнопки кургана не распознан.")
        return
    elif raw.startswith("🏞 "):
        try: await handle_estate_card(message, player, int(parts[-2]), int(parts[-1]))
        except (ValueError, IndexError): await message.answer("Формат владения не распознан.")
        return
    if parts and parts[0] == "👁":
        try: await try_scout(message, player, int(parts[-2]), int(parts[-1]))
        except (ValueError, IndexError): await message.answer("Формат: «разведка X Y».")
        return
    if parts and parts[0] == "🛡" and not command.startswith(("🛡 отправить гарнизон", "🛡 гарнизон всей армией")):
        full = "всей армией" in command
        try: await try_reinforce(message, player, int(parts[-2]), int(parts[-1]), full=full)
        except (ValueError, IndexError): await message.answer("Формат: «подмога X Y».")
        return
    if command.startswith(("⚔ атака ", "⚔ атаковать город ", "⚔ атаковать ")) and not command.startswith("⚔ атаковать владение "):
        if len(parts) < 3 or not parts[-2].isdigit() or not parts[-1].isdigit():
            await message.answer("Формат: «атака X Y».")
            return
        await show_attack_planner(message, player, int(parts[-2]), int(parts[-1]))
        return
    if command.startswith("🏰 "):
        try:
            coord = parts[-1].strip("()") if ";" in parts[-1] else "{};{}".format(parts[-2], parts[-1])
            x, y = (int(v.strip("(;")) for v in coord.split(";"))
            await show_city_card(message, player, x, y)
        except (ValueError, IndexError):
            await message.answer("Формат кнопки города не распознан.")
        return
    if command.startswith("🔥 лагерь "):
        try:
            await show_camp_card(message, player, int(parts[-2]), int(parts[-1]))
        except (ValueError, IndexError):
            await message.answer("Формат: «лагерь X Y».")
        return
    if command.startswith("⚔ выбрать войско "):
        try:
            await show_camp_compose(message, player, int(parts[-2]), int(parts[-1]))
        except (ValueError, IndexError):
            await message.answer("Формат: «выбрать войско X Y».")
        return
    if command.startswith("лагерь поход "):
        try:
            x, y = int(parts[2]), int(parts[3])
            requested = {}
            for i in range(4, len(parts) - 1, 2):
                unit = __import__("game.units", fromlist=["resolve_unit"]).resolve_unit(parts[i])
                if unit and parts[i + 1].isdigit(): requested[unit.code] = int(parts[i + 1])
            await try_destroy_camp(message, player, x, y, selected=requested)
        except (ValueError, IndexError):
            await message.answer("Формат: «лагерь поход X Y пехота 10 обозники 5».")
        return
    if command.startswith("⚔ вся армия: лагерь "):
        try: await try_destroy_camp(message, player, int(parts[-2]), int(parts[-1]), full=True)
        except (ValueError, IndexError): await message.answer("Формат команды похода не распознан.")
        return
    if command.startswith("разорить лагерь ") or command.startswith("⚔ разорить лагерь "):
        try:
            await try_destroy_camp(message, player, int(parts[-2]), int(parts[-1]), full=True)
        except (ValueError, IndexError):
            await message.answer("Формат: «разорить лагерь X Y».")
        return
    for prefix, kind in (("💰 грабёж всей армией ", "rob"), ("⛓ рабы всей армией ", "slaves"),
                         ("⚔ поход всей армией ", "attack")):
        if command.startswith(prefix):
            try: await try_attack(message, player, int(parts[-2]), int(parts[-1]), march_kind=kind, full=True)
            except (ValueError, IndexError): await message.answer("Формат не распознан.")
            return
    for prefix, kind in (("⚔ поход ", "attack"), ("💰 грабёж ", "rob"), ("⛓ рабы ", "slaves")):
        if command.startswith(prefix):
            try: await show_attack_compose(message, player, int(parts[-2]), int(parts[-1]), kind)
            except (ValueError, IndexError): await message.answer("Формат не распознан.")
            return
    if command.startswith("⚔ захватить владение ") or command.startswith("⚔ атаковать владение "):
        try: await handle_estate_capture(message, player, int(parts[-2]), int(parts[-1]))
        except (ValueError, IndexError): await message.answer("Формат: «захватить владение X Y».")
        return
    if command.startswith("⚔ захватить всей армией "):
        try: await handle_estate_capture(message, player, int(parts[-2]), int(parts[-1]), full=True)
        except (ValueError, IndexError): await message.answer("Формат: «владение захват X Y всей армией».")
        return
    if command.startswith("🛡 подмога "):
        try: await try_reinforce(message, player, int(parts[-2]), int(parts[-1]))
        except (ValueError, IndexError): await message.answer("Формат: «подмога X Y».")
        return
    if command.startswith("🚩 отправить отряд "):
        try:
            parts = command.split()
            d = next((row for row in await db.get_discoveries(player["vk_id"]) if int(row["x"]) == int(parts[-2]) and int(row["y"]) == int(parts[-1])), None)
            if not d:
                await message.answer("Этот курган не найден среди разведанных.")
                return
            await try_expedition(message, player, int(d["tier"]), int(parts[-2]), int(parts[-1]), discovery_id=d["id"])

        except (ValueError, IndexError): await message.answer("Формат отряда не распознан.")
        return
    if command.startswith("⚔ всей армией "):
        try:
            parts = command.split()
            d = next((row for row in await db.get_discoveries(player["vk_id"]) if int(row["x"]) == int(parts[-2]) and int(row["y"]) == int(parts[-1])), None)
            if not d:
                await message.answer("Этот курган не найден среди разведанных.")
                return
            await try_expedition(message, player, int(d["tier"]), int(parts[-2]), int(parts[-1]), discovery_id=d["id"], selected=await db.get_army(player["vk_id"]))

        except (ValueError, IndexError): await message.answer("Формат армии не распознан.")
        return
    if command.startswith("🛡 отправить гарнизон "):
        try: await handle_estate_garrison(message, player, int(parts[-2]), int(parts[-1]))
        except (ValueError, IndexError): await message.answer("Формат: «отправить гарнизон X Y».")
        return
    if parts and parts[0] == "гарнизон" and len(parts) >= 3:
        try:
            x, y = int(parts[1]), int(parts[2])
            requested = {}
            for i in range(3, len(parts) - 1, 2):
                unit = __import__("game.units", fromlist=["resolve_unit"]).resolve_unit(parts[i])
                if unit and parts[i + 1].isdigit(): requested[unit.code] = int(parts[i + 1])
            await handle_estate_garrison(message, player, x, y, selected=requested)
        except (ValueError, IndexError): await message.answer("Формат: «гарнизон X Y пехота 10 обозники 2».")
        return
    if command.startswith("🛡 гарнизон всей армией ") or command.startswith("гарнизон всей армией "):
        try: await handle_estate_garrison(message, player, int(parts[-2]), int(parts[-1]), full=True)
        except (ValueError, IndexError): await message.answer("Формат: «гарнизон всей армией X Y».")
        return
    if command == "🏠 вернуть гарнизон": await handle_estate_garrison_return(message, player); return
    if command.startswith("📜 свиток ") or command.startswith("свиток "):
        from game.scrolls import SCROLLS
        try: await try_buy_scroll(message, player, SCROLLS[int(parts[-1]) - 1])
        except (ValueError, IndexError): await message.answer("Выбери свиток цифрой.")
        return
    if parts[0] in ("строить", "улучшить") and len(parts) >= 2:
        code = BUILDING_BY_TITLE.get(" ".join(parts[1:]))
        if code is None: code = BUILDING_BY_CODE.get(parts[1])
        if code: await try_build(message, player, code)
        else: await message.answer("Не знаю такого здания. Открой «Строительство».")
        return
    if parts[0] in ("нанять", "найм") and len(parts) >= 2:
        from game.units import resolve_unit
        count = int(parts[-1]) if parts[-1].isdigit() else 1
        query = " ".join(parts[1:-1]) if parts[-1].isdigit() else " ".join(parts[1:])
        u = resolve_unit(query) if query else None
        if not u:
            # «Нанять 50» после выбора юнита в «Армии» — нанимаем выбранный род.
            menu = player.get("menu") or ""
            if menu.startswith("unit:"):
                u = UNIT_BY_CODE.get(menu.split(":", 1)[1])
        if u: await try_hire(message, player, u, count)
        else: await message.answer("Кого нанять? Открой «Армию».")
        return
    # Роспуск: «💸 распустить пехота» / «распустить пехота 10» / «распустить все пехота».
    if command.startswith("💸 распустить") or (parts and parts[0] == "распустить"):
        from game.units import resolve_unit
        tokens = command.split()
        query = tokens[2:] if tokens and tokens[0] == "💸" else tokens[1:]
        count = None
        if query and query[-1].isdigit():
            count = int(query.pop())
        if query and query[0] == "все":
            count = 10 ** 9
            query = query[1:]
        u = resolve_unit(" ".join(query)) if query else None
        if not u:
            await message.answer("Кого распустить? Укажи род войск, например «💸 распустить пехота».")
            return
        if count is not None:
            await try_dismiss(message, player, u.code, count)
        else:
            await db.set_menu(player["vk_id"], "dismiss:{}".format(u.code))
            await message.answer("Сколько «{}» распустить? Введи число или «все». За распущенных вернётся 20% затрат.".format(u.title), keyboard=kb_dismiss())
        return
    if parts[0] == "исследование" and len(parts) >= 2: await try_research(message, player, parts[1]); return
    # «📜 Полный отчёт N» — открывает сохранённую летопись конкретного боя.
    if command.startswith("📜 полный отчёт"):
        tokens = command.split()
        entry_id = int(tokens[-1]) if len(tokens) >= 3 and tokens[-1].isdigit() else None
        if entry_id:
            await send_history_entry(message, player, entry_id)
        else:
            await send_notifications_menu(message, player)
        return
    if parts[0] == "патруль":
        if len(parts) < 3 or not parts[1].isdigit() or not parts[2].isdigit():
            await message.answer("Формат: «патруль X Y».")
            return
        x, y = int(parts[1]), int(parts[2])
        await try_patrol(message, player, x, y); return
    elif command == "шпионаж":
        await message.answer("Формат: «шпионаж X Y».")
        return
    if parts[0] == "шпионаж" and len(parts) >= 3: await try_spy(message, player, int(parts[1]), int(parts[2])); return
    if parts[0] == "подмога":
        if len(parts) >= 2 and parts[1] == "отзыв":
            await handle_estate_garrison_return(message, player)
        elif len(parts) >= 3 and parts[1].isdigit() and parts[2].isdigit():
            x, y = int(parts[1]), int(parts[2])
            rest = parts[3:]
            if not rest:
                await show_reinforce_compose(message, player, x, y)
            elif "всей" in rest or "армией" in rest:
                await try_reinforce(message, player, x, y, full=True)
            else:
                requested = {}
                for i in range(0, len(rest) - 1, 2):
                    unit = __import__("game.units", fromlist=["resolve_unit"]).resolve_unit(rest[i])
                    if unit and rest[i + 1].isdigit():
                        requested[unit.code] = int(rest[i + 1])
                await try_reinforce(message, player, x, y, selected=requested)
        return
    if parts[0] == "владение":
        if len(parts) >= 4 and parts[1] == "захват":
            try:
                x, y = int(parts[2]), int(parts[3])
                rest = parts[4:]
                if "всей" in rest or "армией" in rest:
                    await handle_estate_capture(message, player, x, y, full=True)
                elif rest:
                    requested = {}
                    for i in range(0, len(rest) - 1, 2):
                        unit = __import__("game.units", fromlist=["resolve_unit"]).resolve_unit(rest[i])
                        if unit and rest[i + 1].isdigit():
                            requested[unit.code] = int(rest[i + 1])
                    await handle_estate_capture(message, player, x, y, selected=requested)
                else:
                    await handle_estate_capture(message, player, x, y)
            except (ValueError, IndexError):
                await message.answer("Формат: «владение захват X Y пехота 10 обозники 2».")
            return
        elif len(parts) >= 4 and parts[1] == "гарнизон": await handle_estate_garrison(message, player, int(parts[-2]), int(parts[-1]))
        elif len(parts) >= 3: await handle_estate_card(message, player, int(parts[-2]), int(parts[-1]))
        return
    if command.startswith("рынок выставить "):
        await handle_market_sell(message, player, parts[2:])
        return
    if command.startswith("рынок купить "):
        await handle_market_buy(message, player, parts[2:])
        return
    if command.startswith("рынок снять ") or command.startswith("рынок отменить "):
        await handle_market_cancel(message, player, parts[2:])
        return
    if parts[0] == "продать":
        await try_sell_dump(message, player, parts[1:]); return
    if parts[0] == "дань":
        await try_transfer(message, player, parts); return
    if parts[0] == "братчина":
        await handle_clan(message, player, command)
        return
    if parts and parts[0] == "сбор":
        await handle_rally(message, player, command)
        return
    if parts and parts[0] == "рынок":
        await send_market_menu(message, player)
        return
    if parts[0] == "дальше":
        x, y = worldmap.random_free_coords(await db.get_all_city_coords())
        await db.set_coords(vk_id, x, y)
        await message.answer("📍 Место подобрано: ({}, {})".format(x, y), keyboard=kb_main()); return
    if parts and parts[0] in ("грабёж", "рабы", "налёт", "осада") and len(parts) >= 3 and parts[1].isdigit() and parts[2].isdigit():
        kind = {"грабёж": "rob", "рабы": "slaves", "налёт": "raid", "осада": "siege"}[parts[0]]
        x, y = int(parts[1]), int(parts[2])
        rest = parts[3:]
        if not rest:
            await show_attack_compose(message, player, x, y, kind)
            return
        if "всей" in rest or "армией" in rest:
            await try_attack(message, player, x, y, march_kind=kind, full=True)
            return
        requested = {}
        for i in range(0, len(rest) - 1, 2):
            unit = __import__("game.units", fromlist=["resolve_unit"]).resolve_unit(rest[i])
            if unit and rest[i + 1].isdigit():
                requested[unit.code] = int(rest[i + 1])
        await try_attack(message, player, x, y, requested=requested, march_kind=kind)
        return
    if parts and parts[0] in ("вылазка", "деблокада") and len(parts) >= 1:
        x, y = int(parts[1]), int(parts[2])
        if parts[0] == "вылазка":
            await try_sortie(message, player, x, y, full=("всей" in parts))
        else:
            await try_relief(message, player, x, y)
        return
    if parts and parts[0] == "отряд" and len(parts) >= 5:
        try:
            x, y = int(parts[1]), int(parts[2])
            requested = {}
            for i in range(3, len(parts) - 1, 2):
                unit = __import__("game.units", fromlist=["resolve_unit"]).resolve_unit(parts[i])
                if unit:
                    requested[unit.code] = int(parts[i + 1])
            await try_attack(message, player, x, y, requested=requested)
        except (ValueError, IndexError):
            await message.answer("Формат: «отряд X Y пехота 10 обозники 2».")
        return
    if parts[0] == "переименовать":
        if len(parts) < 2:
            await begin_input(message, player, "city_name", "✏ Напиши новое название городища (1–40 символов).", kb_settings())
            return
        # Имя берём из исходного текста: norm() приводит к нижнему регистру.
        name = " ".join(raw.split()[1:]).strip()
        await db.set_city_name(vk_id, name[:40])
        await message.answer("✏ Городище переименовано в «{}».".format(name[:40]), keyboard=kb_main())
        return
    if parts[0] == "перенести":
        if len(parts) < 3 or not parts[1].isdigit() or not parts[2].isdigit():
            await message.answer("Формат: «перенести X Y» — 15 серебра.")
            return
        x, y = int(parts[1]), int(parts[2])
        from game import worldmap
        if not (0 <= x < worldmap.SIZE and 0 <= y < worldmap.SIZE):
            await message.answer("Координаты вне карты (0–199).")
            return
        if await db.get_city_at(x, y):
            await message.answer("Там уже чужое городище — выбери другую точку.")
            return
        if not await db.spend_resources(vk_id, {"silver": 15}):
            await message.answer("Не хватает серебра: перенос стоит 15.")
            return
        await db.set_coords(vk_id, x, y)
        await message.answer("🏰 Городище перенесено на ({}, {}).".format(x, y), keyboard=kb_main())
        return
    await message.answer("Не понял команду. Открой «Меню» или напиши «инфо».")


async def dispatcher(message):
    try:
        await route_message(message)
    except Exception:
        log.exception("handler error from %s", getattr(message, "from_id", "unknown"))
        try: await message.answer(config.NOTIFY_FAILED_TEXT)
        except Exception: log.exception("failed to send error notice")


# --- Missing gameplay helpers ---
async def handle_market_sell(message, player, args):
    from game.market import RESOURCE_NAMES
    aliases = {v: k for k, v in RESOURCE_NAMES.items()}
    if len(args) != 3:
        await message.answer("Формат: «рынок выставить дерево 100 3».")
        return
    resource = aliases.get(args[0], args[0])
    if resource not in RES_ORDER or resource == "gold":
        await message.answer("На рынок можно выставлять дерево, еду, камень, железо или серебро.")
        return
    if not all(str(x).isdigit() for x in args[1:]):
        await message.answer("Количество и цена должны быть положительными числами.")
        return
    amount, price = int(args[1]), int(args[2])
    if amount <= 0 or price <= 0:
        await message.answer("Количество и цена должны быть положительными.")
        return
    order_id = await db.create_market_order(player["vk_id"], resource, amount, price)
    if not order_id:
        await message.answer("Недостаточно ресурса для выставления лота.")
        return
    await message.answer("🛒 Лот №{} выставлен: {} ×{} по {} золота.".format(order_id, RES_TITLES[resource], amount, price))
    await send_market_menu(message, player)


async def handle_market_buy(message, player, args):
    if len(args) != 2 or not all(x.isdigit() for x in args):
        await message.answer("Формат: «рынок купить НОМЕР КОЛИЧЕСТВО».")
        return
    order_id, amount = int(args[0]), int(args[1])
    if amount <= 0:
        await message.answer("Количество должно быть положительным.")
        return
    ok, total, seller_id = await db.buy_market_order(player["vk_id"], order_id, amount)
    if not ok:
        await message.answer("Лот недоступен, это твой лот или не хватает золота.")
        return
    await message.answer("✅ Куплено: {} единиц. Списано {} золота.".format(amount, total))
    await send_market_menu(message, player)


async def handle_market_cancel(message, player, args):
    """«рынок снять <номер>» — продавец снимает свой лот; остаток возвращается."""
    if len(args) != 1 or not args[0].isdigit():
        await message.answer("Формат: «рынок снять <номер>».")
        return
    order_id = int(args[0])
    order = await db.get_market_order(order_id)
    if not order or int(order["seller_vk_id"]) != int(player["vk_id"]):
        await message.answer("Это не твой лот или его уже нет.")
        return
    rest = order["remaining"]
    await db.cancel_market_order(player["vk_id"], order_id)
    await message.answer("❌ Лот №{} снят с продажи{}.".format(
        order_id, ", возвращено {} {}".format(rest, RES_TITLES.get(order["resource"], order["resource"]).lower()) if rest else ""))
    await send_market_menu(message, player)


async def try_sell_dump(message, player, args):
    """«продать 100 дерево» — сбыть ресурс по бросовой цене."""
    from game.market import RESOURCE_NAMES, sell_gain
    aliases = {v: k for k, v in RESOURCE_NAMES.items()}
    if len(args) != 2:
        await message.answer("Формат: «продать 100 дерево».")
        return
    num, word = (args[0], args[1]) if args[0].isdigit() else (args[1], args[0])
    if not num.isdigit():
        await message.answer("Формат: «продать 100 дерево».")
        return
    resource = aliases.get(word, word)
    amount = int(num)
    if amount <= 0:
        await message.answer("Количество должно быть положительным.")
        return
    gain = sell_gain(resource, amount)
    if gain < 0:
        await message.answer("По бросовой цене скупают дерево, еду, камень и железо.")
        return
    if not await db.spend_resources(player["vk_id"], {resource: amount}):
        await message.answer("Не хватает {}.".format(RES_TITLES.get(resource, resource).lower()))
        return
    await db.add_gold(player["vk_id"], gain)
    await message.answer("🛒 Продано {} {} за {} золота.".format(
        amount, RES_TITLES.get(resource, resource).lower(), gain))


async def try_transfer(message, player, parts):
    """«дань X Y ресурс N» — отправить караван игроку на координатах."""
    from game.market import RESOURCE_NAMES
    aliases = {v: k for k, v in RESOURCE_NAMES.items()}
    if len(parts) < 5 or not parts[1].isdigit() or not parts[2].isdigit():
        await message.answer("Формат: «дань X Y ресурс N», например: дань 30 111 дерево 100.")
        return
    x, y = int(parts[1]), int(parts[2])
    resource = aliases.get(parts[3], parts[3])
    if resource not in RES_TITLES or not parts[4].isdigit():
        await message.answer("Формат: «дань X Y ресурс N», например: дань 30 111 дерево 100.")
        return
    amount = int(parts[4])
    if amount <= 0:
        await message.answer("Количество должно быть положительным.")
        return
    target = await db.get_city_at(x, y)
    if not target:
        await message.answer("На ({},{}) нет города — каравану некому доставить дань.".format(x, y))
        return
    if int(target["vk_id"]) == int(player["vk_id"]):
        await message.answer("Самому себе караван не шлют.")
        return
    if not await db.spend_resources(player["vk_id"], {resource: amount}):
        await message.answer("Не хватает {}.".format(RES_TITLES.get(resource, resource).lower()))
        return
    dur = worldmap.travel_seconds(player["map_x"], player["map_y"], x, y,
                                  config.MARCH_BASE_REINFORCE, config.MARCH_PER_DIST_REINFORCE)
    await db.schedule_transfer(player["vk_id"], x, y, {resource: amount}, int(time.time()) + dur)
    await message.answer("🐎 Караван отправлен: {} {} → «{}» ({},{}). В пути {}.".format(
        amount, RES_TITLES.get(resource, resource).lower(), target["city_name"], x, y, fmt_duration(dur)))


async def send_scrolls_menu(message, player):
    from game.scrolls import SCROLLS, time_left
    active = await db.get_active_buffs(player["vk_id"])
    lines = [f"📜 Лавка свитков — серебра: {player.get('silver', 0)}"]
    for i, scroll in enumerate(SCROLLS, 1):
        status = ""
        until = active.get(scroll.code) if isinstance(active, dict) else None
        if until:
            status = f" — ⏳ действует ещё {time_left(until)}"
        lines.append(f"{i}. {scroll.title} — {scroll.desc}; цена: {scroll.cost} серебра{status}")
    await message.answer("\n".join(lines), keyboard=kb_numbers(len(SCROLLS)))
    await db.set_menu(player["vk_id"], "scrolls")


async def try_buy_scroll(message, player, s):
    until = await db.get_buff_until(player["vk_id"], s.code)
    if until and until > int(time.time()):
        await message.answer("«{}» уже действует ({}).".format(s.title, __import__("game.scrolls", fromlist=["time_left"]).time_left(until)))
        return
    if player.get("silver", 0) < s.cost:
        await message.answer("Нужно {} серебра.".format(s.cost)); return
    if not await db.spend_resources(player["vk_id"], {"silver": s.cost}):
        await message.answer("Не удалось списать серебро."); return
    await db.set_buff(player["vk_id"], s.code, int(time.time()) + s.hours * 3600)
    await message.answer("📜 Активирован «{}»: {}".format(s.title, s.desc))


def split_army_local(army):
    return __import__("game.battle", fromlist=["split_army"]).split_army(army)


def ru_name(code, nation_units=None):
    from game.units import ru_name as _ru_name
    return _ru_name(code, nation_units)


async def show_camp_card(message, player, x, y):
    """Карточка лагеря ватаги: охрана, добыча и радиус угрозы."""
    from game import raids as raid_mod
    camp = await db.get_camp_at(int(x), int(y))
    if not camp:
        await message.answer("Здесь нет лагеря ватаги.")
        return
    guards = raid_mod.camp_guards(camp["power"])
    loot = raid_mod.camp_loot(camp["power"])
    threatened = await _raid_candidates(int(x), int(y))
    density = len(threatened)
    chance = raid_mod.camp_raid_chance(density)
    avg_gap = int(raid_mod.RAID_CHECK_INTERVAL_SEC / max(chance, 0.01))
    lines = [
        "🔥 Лагерь ватаги ({},{})".format(x, y),
        "Разбойники осели надолго: грабят караваны и города вокруг.",
        "🛡 Охрана: ~{} воинов".format(guards),
        "💰 Добыча при разорении: {}".format(", ".join("{} {}".format(RES_TITLES[r], v) for r, v in loot.items())),
        "⚠ Радиус угрозы: {} клеток · городов в зоне: {}".format(raid_mod.RAID_RADIUS, density),
        "⚔ Набег в среднем: каждые ~{}".format(fmt_duration(avg_gap)),
    ]
    kb = Keyboard()
    kb.row().add(Text("⚔ Разорить лагерь {} {}".format(x, y)))
    kb.row().add(Text("⚔ Выбрать войско {} {}".format(x, y)))
    kb.row().add(Text("Назад"))
    await message.answer("\n".join(lines), keyboard=kb.get_json())
    vp = _menu_map_viewport(player)
    await db.set_menu(player["vk_id"], "camp:{}:{}{}".format(x, y, ":map={}:{}".format(*vp) if vp else ""))


async def show_camp_compose(message, player, x, y):
    camp = await db.get_camp_at(int(x), int(y))
    army = await db.get_army(player["vk_id"])
    if not camp:
        await message.answer("Здесь нет лагеря ватаги.")
        return
    if not army:
        await message.answer("Нет войска для похода.", keyboard=kb_map_nav())
        return
    lines = ["⚔ Поход на лагерь ({},{}): выбери состав".format(x, y), "Укажи положительное количество бойцов и обозников:", ""]
    for slot, count in army.items():
        if count:
            lines.append("• {}: {}".format(UNIT_BY_CODE.get(slot).title if UNIT_BY_CODE.get(slot) else slot, count))
    lines.append("\nКоманда: «лагерь поход {} {} пехота 10 обозники 5»".format(x, y))
    lines.append("Или отправь всю армию кнопкой ниже.")
    kb = Keyboard().row().add(Text("⚔ Вся армия: лагерь {} {}".format(x, y))).row().add(Text("Назад"))
    await message.answer("\n".join(lines), keyboard=kb.get_json())
    vp = _menu_map_viewport(player)
    await db.set_menu(player["vk_id"], "camp_compose:{}:{}{}".format(x, y, ":map={}:{}".format(*vp) if vp else ""))


async def try_destroy_camp(message, player, x, y, selected=None, full=False):
    """Поход на лагерь ватаги с выбранным составом войска."""
    from game import raids as raid_mod
    camp = await db.get_camp_at(int(x), int(y))
    if not camp:
        await message.answer("Здесь нет лагеря ватаги.")
        return
    army = await db.get_army(player["vk_id"])
    if not army:
        await message.answer("Нет войска для похода.")
        return
    busy = await db.get_army_busy(player["vk_id"])
    free = {s: max(0, army.get(s, 0) - busy.get(s, 0)) for s in army}
    free = {s: c for s, c in free.items() if c > 0}
    if not any(free.values()):
        await message.answer("Всё войско уже в походе. Дождись возвращения.")
        return
    if full:
        sent = dict(free)
    else:
        sent = {slot: min(int(count), free.get(slot, 0)) for slot, count in (selected or {}).items() if int(count) > 0}
    if not sent:
        await message.answer("Выбери хотя бы одного бойца положительным числом.")
        return
    for slot, cnt in sent.items():
        await db.add_army(player["vk_id"], slot, -cnt)
    dist = worldmap.distance(player["map_x"], player["map_y"], x, y)
    dur = worldmap.travel_seconds(player["map_x"], player["map_y"], x, y,
                                 config.MARCH_BASE_ATTACK, config.MARCH_PER_DIST_ATTACK)
    try:
        await db.start_march(player["vk_id"], int(x), int(y), sent, int(time.time()) + dur, kind="camp_destroy")
    except Exception:
        for slot, cnt in sent.items():
            await db.add_army(player["vk_id"], slot, cnt)
        await message.answer("Не удалось отправить поход: войско сохранено.")
        return
    guards = raid_mod.camp_guards(camp["power"])
    await message.answer("🔥 Войско выступило к лагерю ватаги ({},{}). Охрана лагеря ~{} воинов. Путь {}.".format(
        x, y, guards, fmt_duration(dur)))


async def try_attack(message, player, x, y, requested=None, march_kind="attack", full=False):
    # Сначала проверяем город, затем лагерь ватаги в этой точке.
    camp = await db.get_camp_at(int(x), int(y))
    if camp:
        await try_destroy_camp(message, player, x, y, requested=requested, full=full)
        return
    target = await db.get_city_at(int(x), int(y))
    if not target: await message.answer("Там глушь — некого атаковать."); return
    if int(target["vk_id"]) == int(player["vk_id"]): await message.answer("Себя пугать походом?"); return
    pclan = await db.get_member_clan(player["vk_id"])
    tclan = await db.get_member_clan(target["vk_id"])
    if pclan and tclan and int(pclan["id"]) != int(tclan["id"]):
        rel = await db.get_diplomacy(pclan["id"], tclan["id"])
        if rel and rel["kind"] == "alliance":
            await message.answer("🤝 «{}» — союзная братчина. Нельзя нападать на союзников.".format(tclan["name"]))
            return
    if march_kind == "rob" and await db.count_recent_raids(player["vk_id"], x, y, 24 * 3600) >= config.ROB_MAX_PER_DAY:
        await message.answer("На этот город уже было {} грабежа за сутки.".format(config.ROB_MAX_PER_DAY))
        return
    army = await db.get_army(player["vk_id"])
    busy = await db.get_army_busy(player["vk_id"])
    free = {s: max(0, army.get(s, 0) - busy.get(s, 0)) for s in army}
    free = {s: c for s, c in free.items() if c > 0}
    sent = dict(free) if full else select_army(free, requested or split_army_local(free)[0], True)
    if not sent: await message.answer("Всё войско уже в походе. Дождись возвращения."); return
    for slot, cnt in sent.items(): await db.add_army(player["vk_id"], slot, -cnt)
    dist = worldmap.distance(player["map_x"], player["map_y"], target["map_x"], target["map_y"])
    dur = worldmap.travel_seconds(player["map_x"], player["map_y"], target["map_x"], target["map_y"], config.MARCH_BASE_ATTACK, config.MARCH_PER_DIST_ATTACK)
    try: await db.start_march(player["vk_id"], target["map_x"], target["map_y"], sent, int(time.time()) + dur, kind=march_kind)
    except Exception:
        for slot, cnt in sent.items(): await db.add_army(player["vk_id"], slot, cnt)
        await message.answer("Не удалось отправить поход: войско сохранено."); return
    if march_kind == "rob":
        await db.log_raid(player["vk_id"], target["vk_id"], x, y)
    emoji, title, _ = KIND_LABELS.get(march_kind, KIND_LABELS["attack"])
    await message.answer("{} {} на «{}» выступил. Состав: {}. Путь {}.".format(
        emoji, title, target["city_name"],
        ", ".join("{} ×{}".format(UNIT_BY_CODE[k].title, v) for k,v in sent.items()), fmt_duration(dur)))


async def try_sortie(message, player, x, y, requested=None, full=False):
    """Вылазка: защитник бьёт по осадному кольцу своего города."""
    city = await db.get_city_at(int(x), int(y))
    if not city or int(city["vk_id"]) != int(player["vk_id"]):
        await message.answer("Вылазку можно делать только из своего города под осадой.")
        return
    siege = await db.get_siege_for_target(city["vk_id"])
    if not siege:
        await message.answer("Твой город не осаждают — вылазку делают под осадой.")
        return
    army = await db.get_army(player["vk_id"])
    busy = await db.get_army_busy(player["vk_id"])
    free = {s: max(0, army.get(s, 0) - busy.get(s, 0)) for s in army if army.get(s, 0) > busy.get(s, 0)}
    sent = dict(free) if full else select_army(free, requested or split_army_local(free)[0], True)
    if not sent:
        await message.answer("Всё войско уже в походе.")
        return
    for slot, cnt in sent.items(): await db.add_army(player["vk_id"], slot, -cnt)
    dur = 120 + worldmap.travel_seconds(player["map_x"], player["map_y"], int(x), int(y),
                                        config.MARCH_BASE_ATTACK, config.MARCH_PER_DIST_ATTACK)
    try:
        await db.start_march(player["vk_id"], int(x), int(y), sent, int(time.time()) + dur, kind="sortie")
    except Exception:
        for slot, cnt in sent.items(): await db.add_army(player["vk_id"], slot, cnt)
        await message.answer("Не удалось выступить: войско сохранено.")
        return
    await message.answer("🏹 Вылазка выступила. Состав: {}. Путь {}.".format(
        ", ".join("{} ×{}".format(UNIT_BY_CODE[k].title, v) for k, v in sent.items()), fmt_duration(dur)))


async def try_relief(message, player, x, y, requested=None, full=False):
    """Деблокада: союзник бьёт по осадному кольцу чужого города."""
    city = await db.get_city_at(int(x), int(y))
    if not city:
        await message.answer("Там нет города под осадой.")
        return
    siege = await db.get_siege_for_target(city["vk_id"])
    if not siege:
        await message.answer("«{}» не под осадой — деблокировать нечего.".format(city["city_name"]))
        return
    army = await db.get_army(player["vk_id"])
    busy = await db.get_army_busy(player["vk_id"])
    free = {s: max(0, army.get(s, 0) - busy.get(s, 0)) for s in army if army.get(s, 0) > busy.get(s, 0)}
    sent = dict(free) if full else select_army(free, requested or split_army_local(free)[0], True)
    if not sent:
        await message.answer("Всё войско уже в походе.")
        return
    for slot, cnt in sent.items(): await db.add_army(player["vk_id"], slot, -cnt)
    dur = 120 + worldmap.travel_seconds(player["map_x"], player["map_y"], int(x), int(y),
                                        config.MARCH_BASE_ATTACK, config.MARCH_PER_DIST_ATTACK)
    try:
        await db.start_march(player["vk_id"], int(x), int(y), sent, int(time.time()) + dur, kind="relief")
    except Exception:
        for slot, cnt in sent.items(): await db.add_army(player["vk_id"], slot, cnt)
        await message.answer("Не удалось выступить: войско сохранено.")
        return
    await message.answer("🕊 Деблокада выступила к {}. Состав: {}. Путь {}.".format(
        city["city_name"], ", ".join("{} ×{}".format(UNIT_BY_CODE[k].title, v) for k, v in sent.items()), fmt_duration(dur)))


KIND_LABELS = {
    "attack": ("⚔", "Поход", "поход"),
    "raid": ("⚡", "Налёт", "налёт"),
    "rob": ("💰", "Грабёж", "грабёж"),
    "slaves": ("⛓", "Захват рабов", "рабы"),
    "siege": ("⚔", "Осада", "осада"),
    "sortie": ("🏹", "Вылазка", "вылазка"),
    "relief": ("🕊", "Деблокада", "деблокада"),
    "reinforce": ("🛡", "Подмога", "подмога"),
}


async def _clan_relation(player, target):
    """(статус, название братчины): статус отношений братчин игрока и цели."""
    pclan = await db.get_member_clan(player["vk_id"])
    tclan = await db.get_member_clan(target["vk_id"])
    if not pclan or not tclan:
        return (None, None)
    if int(pclan["id"]) == int(tclan["id"]):
        return ("same", tclan["name"])
    rel = await db.get_diplomacy(pclan["id"], tclan["id"])
    if rel and rel["kind"] == "alliance":
        return ("alliance", tclan["name"])
    if rel and rel["kind"] == "war":
        return ("war", tclan["name"])
    return (None, None)


async def show_city_card(message, player, x, y):
    target = _as_dict(await db.get_city_at(int(x), int(y)))
    if not target:
        await message.answer("На ({},{}) больше нет города.".format(x, y))
        return
    if int(target["vk_id"]) == int(player["vk_id"]):
        siege = await db.get_siege_for_target(target["vk_id"])
        if not siege:
            await message.answer("Это твой город — атаковать себя незачем.")
            return
    army = await db.get_army(target["vk_id"])
    approx = max(1, round(sum(army.values()) / 10) * 10)
    nation = NATIONS.get(target["nation"], {})
    wealth = sum(target.get(k, 0) for k in ("gold", "wood", "grain", "stone", "iron"))
    tier = "богато" if wealth >= 6000 else ("средне" if wealth >= 1500 else "бедно")
    rel, clan_name = await _clan_relation(player, target)
    rel_line = ""
    if rel == "alliance":
        rel_line = "\n🤝 Союзная братчина «{}» — нападать нельзя!".format(clan_name)
    elif rel == "war":
        rel_line = "\n🔥 Война с братчиной «{}» — атака усилена на +{}%!".format(clan_name, round((config.WAR_ATTACK_BONUS - 1) * 100))
    elif rel == "same":
        rel_line = "\n🛡 Своя братчина «{}».".format(clan_name)
    text = (
        "🏰 «{}» ({},{})\n"
        "👑 {}, племя «{}»{}\n"
        "⚔ Войско на глаз: ~{}\n"
        "💰 Амбары: {} (оценка)"
    ).format(target["city_name"], x, y, target["name"], nation.get("title", "народ"), rel_line, approx, tier)
    kb = Keyboard()
    siege = await db.get_siege_for_target(target["vk_id"])
    # Таймер осады и свободное войско для вылазки видны на карточке города.
    free = 0
    if siege:
        now = int(time.time())
        left = fmt_duration(max(0, siege["ends_at"] - now))
        if int(target["vk_id"]) == int(player["vk_id"]):
            busy = await db.get_army_busy(target["vk_id"])
            free = sum(max(0, army.get(s, 0) - busy.get(s, 0)) for s in army)
            # Сила осадного войска — по разведке, с отклонением ±30% по каждому роду.
            b_lines, b_total = [], 0
            for slot, count in (siege.get("army") or {}).items():
                if not count:
                    continue
                guess = max(1, round(count * random.uniform(0.7, 1.3)))
                b_lines.append("{} ~{}".format(ru_name(slot).capitalize(), guess))
                b_total += guess
            text += "\n⏳ Твой город осаждён: ещё {}\n🔥 Припасы осаждающих: {}% · 🏹 для вылазки свободно {} воинов".format(
                left, siege["supplies"], free)
            if b_total:
                text += "\n⚔ Осадное войско (по разведке, ±30%): ~{} воинов\n  {}".format(
                    b_total, ", ".join(b_lines))
        else:
            text += "\n⏳ Город осаждён: ещё {} · припасы осаждающих {}%".format(left, siege["supplies"])
    text += "\n\nВыбери действие:"
    if siege:
        if int(target["vk_id"]) == int(player["vk_id"]):
            kb.row().add(Text("🏹 Вылазка ({} воинов) {} {}".format(free, x, y)))
            kb.row().add(Text("🏹 Вылазка всей армией {} {}".format(x, y)))
        else:
            kb.row().add(Text("🕊 Деблокада {} {}".format(x, y)))
            kb.row().add(Text("🕊 Деблокада всей армией {} {}".format(x, y)))
    kb.row().add(Text("⚔ Атаковать {} {}".format(x, y)))
    kb.row().add(Text("👁 Разведать {} {}".format(x, y)))
    kb.row().add(Text("🛡 Подмога {} {}".format(x, y)))
    kb.row().add(Text("Назад"))
    if siege and int(siege["attacker_vk_id"]) == int(player["vk_id"]):
        kb.row().add(Text("🏳 Снять осаду {} {}".format(x, y)))
    await message.answer(text, keyboard=kb.get_json())
    vp = _menu_map_viewport(player)
    await db.set_menu(player["vk_id"], "city:{}:{}{}".format(x, y, ":map={}:{}".format(*vp) if vp else ""))


async def show_attack_planner(message, player, x, y):
    # Лагерь ватаги в точке — открываем карточку лагеря вместо планировщика атаки на город.
    camp = await db.get_camp_at(int(x), int(y))
    if camp:
        await show_camp_card(message, player, x, y)
        return
    target = await db.get_city_at(int(x), int(y))
    if not target:
        await message.answer("Там глушь — некого атаковать.")
        return
    war_hint = ""
    rel, _ = await _clan_relation(player, target)
    if rel == "alliance":
        war_hint = "\n🤝 Это союзная братчина — атака запрещена!"
    elif rel == "war":
        war_hint = "\n🔥 Война с братчиной: сила атаки ×{}".format(config.WAR_ATTACK_BONUS)
    text = (
        "⚔ Цель: «{}» ({},{}){}\n"
        "Выбери вид похода:\n"
        "• ⚔ Поход — обычная атака (20% добычи)\n"
        "• 💰 Грабёж — до 50% казны, не чаще 2 раз в день\n"
        "• ⛓ Захват рабов — до 30% жителей в полон (золото по возвращении)\n"
        "После выбора вида укажешь состав: «поход {} {} пехота 10 обозники 2» или всей армией."
    ).format(target["city_name"], x, y, war_hint, x, y)
    kb = Keyboard()
    kb.row().add(Text("⚔ Поход {} {}".format(x, y)))
    kb.row().add(Text("💰 Грабёж {} {}".format(x, y)))
    kb.row().add(Text("⛓ Рабы {} {}".format(x, y)))
    kb.row().add(Text("👁 Разведать {} {}".format(x, y)))
    kb.row().add(Text("Назад"))
    await message.answer(text, keyboard=kb.get_json())
    vp = _menu_map_viewport(player)
    await db.set_menu(player["vk_id"], "attackplan:{}:{}{}".format(x, y, ":map={}:{}".format(*vp) if vp else ""))


async def show_attack_compose(message, player, x, y, kind):
    target = await db.get_city_at(int(x), int(y))
    if not target:
        await message.answer("Там глушь — некого атаковать.")
        return
    emoji, title, cmd = KIND_LABELS.get(kind, KIND_LABELS["attack"])
    kb = Keyboard()
    kb.row().add(Text("{} {} всей армией {} {}".format(emoji, cmd.capitalize(), x, y)))
    kb.row().add(Text("Назад"))
    await message.answer(
        "{} {} «{}» ({},{})\n\nСостав текстом:\n«{} {} {} пехота 10 обозники 2»\nили кнопкой «всей армией».".format(
            emoji, title, target["city_name"], x, y, cmd, x, y),
        keyboard=kb.get_json())
    vp = _menu_map_viewport(player)
    await db.set_menu(player["vk_id"], "attackcompose:{}:{}:{}{}".format(x, y, kind, ":map={}:{}".format(*vp) if vp else ""))


async def show_reinforce_compose(message, player, x, y):
    target = await db.get_city_at(int(x), int(y))
    if not target:
        await message.answer("Там никого нет.")
        return
    kb = Keyboard()
    kb.row().add(Text("🛡 Подмога всей армией {} {}".format(x, y)))
    kb.row().add(Text("Назад"))
    await message.answer(
        "🛡 Подмога «{}» ({},{})\nСостав: «подмога {} {} пехота 10 обозники 2»\nили всей армией:".format(
            target["city_name"], x, y, x, y),
        keyboard=kb.get_json())
    vp = _menu_map_viewport(player)
    await db.set_menu(player["vk_id"], "reinforce:{}:{}{}".format(x, y, ":map={}:{}".format(*vp) if vp else ""))


async def try_reinforce(message, player, x, y, full=False, selected=None):
    target = await db.get_city_at(int(x), int(y))
    if not target: await message.answer("Там никого нет — гарнизону нечего охранять."); return
    if int(target["vk_id"]) == int(player["vk_id"]): await message.answer("Это твой собственный город."); return
    if selected is None and not full:
        await show_reinforce_compose(message, player, x, y)
        return
    army = await db.get_army(player["vk_id"])
    sent = dict(army) if full else select_army(army, selected or {}, True)
    if not sent: await message.answer("Нет войска для подмоги."); return
    await try_attack(message, player, x, y, requested=sent, march_kind="reinforce")


async def try_spy(message, player, x, y):
    levels = await db.get_levels(player["vk_id"])
    if levels.get("spy_guild", {}).get("level", 0) < 1: await message.answer("Некого послать: построй Гильдию лазутчиков."); return
    if await db.get_spy_mission(player["vk_id"]): await message.answer("Лазутчики уже в поле."); return
    dist = worldmap.distance(player["map_x"], player["map_y"], x, y)
    dur = worldmap.travel_seconds(player["map_x"], player["map_y"], x, y, 30, 60)
    dur = max(30, int(dur * spy_speed_mult(levels.get("spy_guild", {}).get("level", 0))))
    await db.start_spy_mission(player["vk_id"], x, y, int(time.time()) + dur)
    await message.answer("🕵 Лазутчики отправлены к ({},{}), вернутся через {}.".format(x, y, fmt_duration(dur)))


async def send_rally_menu(message, player, clan, rally=None):
    rally = rally or await db.get_rally(clan["id"])
    role = _clan_role(clan)
    lines = ["⚔ Ратный сбор — братчина «{}»".format(clan["name"])]
    kb = Keyboard(inline=True)
    if not rally:
        lines.append("Сбора нет. Создай дружину на вражеской точке.")
        lines.append("Напиши: «сбор X Y» — объявить сбор у (X;Y).")
        lines.append("🤝 На город союзной братчины сбор объявить нельзя.")
        if role in ("leader", "officer"):
            kb.row().add(Text("⚔ Создать сбор"))
    else:
        left = max(0, int(rally["arrive_at"]) - int(time.time()))
        lines.append("📍 Точка: ({}, {})".format(rally["x"], rally["y"]))
        lines.append("⏳ До выступления: {}".format(fmt_duration(left)))
        total = 0
        for c in rally["contributions"]:
            cnt = sum(c["army"].values())
            total += cnt
            who = await db.get_player(c["vk"])
            lines.append("• {} — {} воинов".format(who["name"] if who else "Кто-то", cnt))
        lines.append("Всего: {} воинов".format(total))
        if left <= 0:
            lines.append("⚠ Дружина уже выступила к точке — жди исхода.")
        else:
            kb.row().add(Text("⚔ Вступить войском"))
        if role in ("leader", "officer"):
            kb.row().add(Text("🚫 Отменить сбор"))
    kb.row().add(Text("Назад"))
    await message.answer("\n".join(lines), keyboard=kb.get_json())
    await db.set_menu(player["vk_id"], "clan:rally")


async def handle_rally(message, player, command):
    clan = await db.get_member_clan(player["vk_id"])
    if not clan:
        await message.answer("🤝 Для ратного сбора нужно состоять в братчине.")
        return
    cmd = command
    if cmd.startswith("братчина"):
        cmd = cmd[len("братчина"):].strip()
    if cmd.startswith("сбор"):
        cmd = cmd[4:].strip()
    args = cmd.split()
    if not args or args[0] == "меню":
        await send_rally_menu(message, player, clan)
        return
    if args[0] in ("вступить", "войском", "в", "бой"):
        rest = args[1:]
        if rest and rest[0] in ("бой", "войском"):
            rest = rest[1:]
        await join_rally(message, player, rest)
        return
    if args[0] in ("отменить", "отмена", "отмен"):
        await cancel_rally(message, player, clan)
        return
    if args[0] == "создать":
        await message.answer("Напиши: «сбор X Y» — точка ратного сбора.")
        return
    if args[0].isdigit() and len(args) >= 2 and args[1].isdigit():
        await create_rally_cmd(message, player, clan, int(args[0]), int(args[1]))
        return
    await send_rally_menu(message, player, clan)


async def create_rally_cmd(message, player, clan, x, y):
    role = _clan_role(clan)
    if role not in ("leader", "officer"):
        await message.answer("Только глава и старшины собирают дружину.")
        return
    if not (0 <= x < worldmap.SIZE and 0 <= y < worldmap.SIZE):
        await message.answer("Точка вне мира (размер {}×{}).".format(worldmap.SIZE, worldmap.SIZE))
        return
    target = await db.get_city_at(x, y)
    if target:
        rel, cname = await _clan_relation(player, target)
        if rel == "alliance":
            await message.answer("🤝 ({};{}) — город союзной братчины «{}». Нельзя собирать дружину на союзников.".format(x, y, cname))
            return
    if await db.get_rally(clan["id"]):
        await message.answer("У братчины уже есть активный сбор.")
        return
    army = await db.get_army(player["vk_id"])
    combat, _ = split_army_local(army)
    chosen = {code: count for code, count in combat.items() if count > 0}
    if not chosen:
        await message.answer("Сначала найми боевых воинов — собирать сбор нечем.")
        return
    dur = 120 + worldmap.travel_seconds(
        player["map_x"], player["map_y"], x, y,
        config.MARCH_BASE_ATTACK, config.MARCH_PER_DIST_ATTACK)
    for code, count in chosen.items():
        await db.add_army(player["vk_id"], code, -count)
    await db.create_rally(clan["id"], player["vk_id"], x, y, int(time.time()) + dur, chosen)
    await notify_clan_members(clan["id"], "⚔ Ратный сбор объявлен у ({}, {})! Вступи: «сбор в бой» или кнопкой в разделе.".format(x, y))
    await send_rally_menu(message, player, clan)


async def join_rally(message, player, rest=None):
    clan = await db.get_member_clan(player["vk_id"])
    if not clan:
        await message.answer("Ты не состоишь в братчине.")
        return
    rally = await db.get_rally(clan["id"])
    if not rally:
        await message.answer("Активного ратного сбора нет.")
        return
    if int(rally["arrive_at"]) <= int(time.time()):
        await message.answer("Сбор уже выступил — вступить нельзя.")
        return
    if any(int(c["vk"]) == int(player["vk_id"]) for c in rally["contributions"]):
        await message.answer("Ты уже участвуешь в этом сборе.")
        return
    army = await db.get_army(player["vk_id"])
    combat, _ = split_army_local(army)
    chosen = {}
    if rest:
        for i in range(0, len(rest) - 1, 2):
            unit = __import__("game.units", fromlist=["resolve_unit"]).resolve_unit(rest[i])
            if unit and rest[i + 1].isdigit():
                chosen[unit.code] = min(combat.get(unit.code, 0), int(rest[i + 1]))
    else:
        chosen = {code: count for code, count in combat.items() if count > 0}
    if not chosen:
        await message.answer("Нет боевых воинов для участия.")
        return
    for code, count in chosen.items():
        await db.add_army(player["vk_id"], code, -count)
    if not await db.join_rally(clan["id"], player["vk_id"], chosen):
        for code, count in chosen.items():
            await db.add_army(player["vk_id"], code, count)
        await message.answer("Ты уже участвуешь в этом сборе.")
        return
    await notify_clan_members(clan["id"], "⚔ {} вступил в ратный сбор: {} воинов.".format(
        player.get("name", "Кто-то"), sum(chosen.values())))
    await send_rally_menu(message, player, clan)


async def cancel_rally(message, player, clan):
    role = _clan_role(clan)
    rally = await db.get_rally(clan["id"])
    if not rally:
        await message.answer("Активного ратного сбора нет.")
        return
    if role not in ("leader", "officer") and int(rally["initiator"]) != int(player["vk_id"]):
        await message.answer("Ты не можешь отменить сбор — это может глава, старшина или тот, кто его объявил.")
        return
    await db.cancel_rally_refund(clan["id"])
    await notify_clan_members(clan["id"], "🏳 Ратный сбор отменён — войско возвращается домой.")
    await send_rally_menu(message, player, clan)

ROLE_TITLES = {"leader": "глава", "officer": "старшина", "member": "дружинник"}


def _clan_role(clan):
    return clan["member_role"] if "member_role" in clan.keys() else "member"


async def notify_clan_members(clan_id, text):
    for vk_id in await db.clan_member_ids(clan_id):
        await notify(vk_id, text)


def kb_clan_main(role):
    kb = Keyboard()
    kb.row().add(Text("💰 Казна")).add(Text("📦 Взнос")).add(Text("👥 Участники"))
    kb.row().add(Text("🚪 Выйти")).add(Text("⚔ Ратный сбор")).add(Text("🤝 Дипломатия"))
    if role in ("leader", "officer"):
        kb.row().add(Text("✉️ Пригласить")).add(Text("🛡 Назначить")).add(Text("🚫 Исключить"))
    if role == "leader":
        kb.row().add(Text("💥 Распустить"))
    kb.row().add(Text("Назад"))
    return kb


async def send_clan_menu(message, player, clan=None):
    clan = clan or await db.get_member_clan(player["vk_id"])
    if not clan:
        kb = Keyboard(inline=True)
        kb.row().add(Text("✍️ Создать братчину"))
        orphaned = await db.count_orphan_memberships(player["vk_id"])
        txt = "🤝 Ты пока не в братчине.\n\n"
        txt += "Создай свою: нажми кнопку или напиши «братчина создать <название>»."
        if orphaned:
            txt += "\n\n⚠ Найдены повреждённые записи о твоих членствах ({}) — нажми «Починить», и я удалю их одной командой.".format(orphaned)
            kb.row().add(Text("🧹 Починить членства"))
        await message.answer(txt, keyboard=kb.get_json())
        await db.set_menu(player["vk_id"], "clan:main")
        return
    role = _clan_role(clan)
    members = await db.clan_members_info(clan["id"])
    leader = next((m for m in members if m["role"] == "leader"), None)
    lines = [
        "🤝 Братчина «{}»".format(clan["name"]),
        "👑 Глава: {}".format(leader["name"] if leader else "—"),
        "🛡 Участников: {}".format(len(members)),
        "👤 Твоя роль: {}".format(ROLE_TITLES.get(role, "дружинник")),
        "",
        "Участники:",
    ]
    for m in members:
        mark = "👑" if m["role"] == "leader" else ("🛡" if m["role"] == "officer" else "•")
        lines.append("{} {} — {}".format(mark, m["name"], ROLE_TITLES.get(m["role"], "дружинник")))
    kb = kb_clan_main(role)
    await message.answer("\n".join(lines), keyboard=kb.get_json())
    await db.set_menu(player["vk_id"], "clan:main")


async def send_clan_treasury(message, player, clan):
    role = _clan_role(clan)
    lines = ["💰 Казна братчины «{}»".format(clan["name"])]
    treas = {r: clan[r] or 0 for r in RES_ORDER}
    if not any(treas.values()):
        lines.append("Казна пуста — пополни её взносом.")
    else:
        for r in RES_ORDER:
            if treas[r]:
                lines.append("  {} {}: {}".format(EMOJI.get(r, "•"), RES_TITLES[r], int(treas[r])))
    lines.append("\nВзнос: «братчина взнос дерево 100»")
    if role in ("leader", "officer"):
        lines.append("Выдать участнику: «братчина выдать <ID> дерево 100»")
        lines.append("Свиток для всех: «братчина свиток <название>»")
    lines.append("Журнал: «братчина история»")
    kb = Keyboard(inline=True)
    kb.row().add(Text("братчина взнос дерево 100")).add(Text("братчина взнос еда 100"))
    kb.row().add(Text("братчина взнос золото 50")).add(Text("братчина взнос камень 100"))
    kb.row().add(Text("📜 История")).add(Text("💰 Казна"))
    if role in ("leader", "officer"):
        kb.row().add(Text("📤 Выдать")).add(Text("📜 Свиток для всех"))
    kb.row().add(Text("Назад"))
    await message.answer("\n".join(lines), keyboard=kb.get_json())
    await db.set_menu(player["vk_id"], "clan:treasury")


async def send_clan_treasury_log(message, player, clan):
    rows = await db.get_treasury_log(clan["id"])
    lines = ["📜 Журнал казны — «{}»".format(clan["name"])]
    if not rows:
        lines.append("Пока пусто: вклады, выдачи и свитки появятся здесь.")
    for r in rows:
        ago = int(time.time()) - int(r.get("ts") or 0)
        when = "только что" if ago < 60 else "{} мин назад".format(ago // 60)
        actor = r.get("actor_name") or ("Кто-то" if r.get("vk_id") else "—")
        amount = r.get("amount")
        res_name = RES_TITLES.get(r.get("resource"), (r.get("resource") or "").lower())
        if r["kind"] == "donate":
            lines.append("• 📦 {} внёс +{} {} — {}".format(actor, amount, res_name, when))
        elif r["kind"] == "payout":
            target = r.get("target_name") or "участнику"
            lines.append("• 📤 {} выдал {} {} (кому: {}) — {}".format(actor, amount, res_name, target, when))
        elif r["kind"] == "scroll":
            lines.append("• 📜 {} купил свиток «{}» за {} серебра — {}".format(actor, r.get("note") or "?", amount, when))
        elif r["kind"] == "tithe":
            lines.append("• 💰 {} принёс десятину: +{} {} — {}".format(actor, amount, res_name, when))
        else:
            lines.append("• {}".format(r.get("note") or r["kind"]))
    kb = Keyboard(inline=True)
    kb.row().add(Text("💰 Казна")).add(Text("Назад"))
    await message.answer("\n".join(lines), keyboard=kb.get_json())
    await db.set_menu(player["vk_id"], "clan:treasury_log")


async def send_clan_members(message, player, clan):
    members = await db.clan_members_info(clan["id"])
    lines = ["👥 Участники братчины «{}»:".format(clan["name"])]
    for m in members:
        lines.append("• {} — {} ({})".format(
            m["name"], ROLE_TITLES.get(m["role"], "дружинник"), m["city_name"] or "—"))
    kb = Keyboard(inline=True)
    kb.row().add(Text("💰 Казна")).add(Text("Назад"))
    await message.answer("\n".join(lines), keyboard=kb.get_json())
    await db.set_menu(player["vk_id"], "clan:members")


async def send_clan_diplomacy(message, player, clan):
    role = _clan_role(clan)
    lines = ["🤝 Дипломатия — братчина «{}»".format(clan["name"])]
    rels = await db.diplomacy_list(clan["id"])
    if not rels:
        lines.append("Пока нет ни союзов, ни войн.")
    for r in rels:
        if r["kind"] == "war":
            lines.append("⚔ Война с «{}» — атака против неё +{}%".format(
                r["name"], int((config.WAR_ATTACK_BONUS - 1) * 100)))
        elif r["kind"] == "alliance":
            lines.append("🤝 Союз с «{}» — нападать друг на друга нельзя".format(r["name"]))
        else:
            lines.append("✉️ «{}» предлагает союз".format(r["name"]))
    lines.append("\nКоманды главы:")
    lines.append("• «братчина союз <название>» — предложить союз")
    lines.append("• «братчина война <название>» — объявить войну")
    lines.append("• «братчина мир <название>» — заключить мир")
    kb = Keyboard(inline=True)
    if role == "leader":
        kb.row().add(Text("🤝 Предложить союз")).add(Text("⚔ Объявить войну")).add(Text("🕊 Мир"))
        for r in rels:
            if r["kind"] == "alliance_request" and int(r["requested_by"]) != int(clan["id"]):
                kb.row().add(Text("🤝 Принять союз {}".format(r["name"])))
                kb.row().add(Text("🚫 Отклонить {}".format(r["name"])))
    kb.row().add(Text("Назад"))
    await message.answer("\n".join(lines), keyboard=kb.get_json())
    await db.set_menu(player["vk_id"], "clan:diplomacy")


async def handle_clan_alliance(message, player, clan, sub):
    role = _clan_role(clan)
    if role != "leader":
        await message.answer("Только глава братчины ведёт дипломатию.")
        return
    args = sub.split()
    action = args[1] if len(args) > 1 else "предложить"
    if action in ("принять", "отклонить"):
        name = " ".join(args[2:]) if len(args) > 2 else ""
    else:
        action = "предложить"
        name = " ".join(args[1:])
    if not name:
        await message.answer("Напиши «братчина союз <название>» — предложить,\n«братчина союз принять <название>» — принять.")
        return
    target = await db.get_clan_by_name_ci(name)
    if not target:
        await message.answer("Нет такой братчины.")
        return
    tid = int(target["id"])
    if tid == int(clan["id"]):
        await message.answer("С самими собой союз не заключают.")
        return
    existing = await db.get_diplomacy(clan["id"], tid)
    if action == "принять":
        if not existing or existing["kind"] != "alliance_request" or int(existing["requested_by"]) != tid:
            await message.answer("«{}» не предлагала тебе союз.".format(target["name"]))
            return
        await db.set_diplomacy(clan["id"], tid, "alliance")
        await notify_clan_members(clan["id"], "🤝 Союз с братчиной «{}» заключён!".format(target["name"]))
        await notify_clan_members(tid, "🤝 Братчина «{}» приняла твой союз!".format(clan["name"]))
        await send_clan_diplomacy(message, player, clan)
        return
    if action == "отклонить":
        if not existing or existing["kind"] != "alliance_request" or int(existing["requested_by"]) != tid:
            await message.answer("«{}» не предлагала тебе союз.".format(target["name"]))
            return
        await db.remove_diplomacy(clan["id"], tid)
        await notify_clan_members(tid, "🚫 Братчина «{}» отклонила предложение союза.".format(clan["name"]))
        await send_clan_diplomacy(message, player, clan)
        return
    # Предложение союза.
    if existing:
        if existing["kind"] == "alliance":
            await message.answer("С «{}» уже союз.".format(target["name"]))
        elif existing["kind"] == "war":
            await message.answer("Сначала заключи мир: «братчина мир {}».".format(target["name"]))
        elif int(existing["requested_by"]) == int(clan["id"]):
            await message.answer("Ты уже предлагал союз «{}» — жди ответа.".format(target["name"]))
        else:
            await message.answer("«{}» сама предложила союз — прими: «братчина союз принять {}».".format(
                target["name"], target["name"]))
        return
    await db.set_diplomacy(clan["id"], tid, "alliance_request", requested_by=int(clan["id"]))
    await notify(int(target["leader_vk_id"]), "🤝 Глава «{}» предлагает союз братчине «{}».\nПринять: «братчина союз принять {}».".format(
        clan["name"], target["name"], clan["name"]))
    await message.answer("✉️ Предложение союза отправлено главе «{}».".format(target["name"]))
    await send_clan_diplomacy(message, player, clan)


async def handle_clan_war(message, player, clan, sub):
    role = _clan_role(clan)
    if role != "leader":
        await message.answer("Только глава братчины объявляет войну.")
        return
    args = sub.split()
    name = " ".join(args[1:])
    if not name:
        await message.answer("Напиши «братчина война <название>».")
        return
    target = await db.get_clan_by_name_ci(name)
    if not target:
        await message.answer("Нет такой братчины.")
        return
    tid = int(target["id"])
    if tid == int(clan["id"]):
        await message.answer("Воевать с самими собой — так себе затея.")
        return
    existing = await db.get_diplomacy(clan["id"], tid)
    if existing and existing["kind"] == "war":
        await message.answer("С «{}» уже идёт война.".format(target["name"]))
        return
    await db.set_diplomacy(clan["id"], tid, "war")
    await notify_clan_members(clan["id"], "⚔ Война с братчиной «{}» объявлена! Атака против неё +{}%.".format(
        target["name"], int((config.WAR_ATTACK_BONUS - 1) * 100)))
    await notify_clan_members(tid, "🔥 Братчина «{}» объявила вам войну!".format(clan["name"]))
    await send_clan_diplomacy(message, player, clan)


async def handle_clan_peace(message, player, clan, sub):
    role = _clan_role(clan)
    if role != "leader":
        await message.answer("Только глава братчины заключает мир.")
        return
    args = sub.split()
    name = " ".join(args[1:])
    if not name:
        await message.answer("Напиши «братчина мир <название>».")
        return
    target = await db.get_clan_by_name_ci(name)
    if not target:
        await message.answer("Нет такой братчины.")
        return
    tid = int(target["id"])
    existing = await db.get_diplomacy(clan["id"], tid)
    if not existing:
        await message.answer("С «{}» нет ни войны, ни союза.".format(target["name"]))
        return
    await db.remove_diplomacy(clan["id"], tid)
    await notify_clan_members(clan["id"], "🕊 Мир с братчиной «{}» заключён.".format(target["name"]))
    await notify_clan_members(tid, "🕊 Братчина «{}» заключила мир.".format(clan["name"]))
    await send_clan_diplomacy(message, player, clan)


async def handle_clan_donate(message, player, clan, sub):
    args = sub.split()
    if len(args) < 3 or not args[2].isdigit():
        await send_clan_treasury(message, player, clan)
        return
    from game.market import RESOURCE_NAMES
    aliases = {v: k for k, v in RESOURCE_NAMES.items()}
    resource = aliases.get(args[1], args[1])
    amount = int(args[2])
    if resource not in RES_ORDER or amount <= 0:
        await message.answer("В казну вносится золото, дерево, еда, камень, железо или серебро.")
        return
    if not await db.donate_to_clan(player["vk_id"], clan["id"], {resource: amount}):
        await message.answer("Не хватает {}.".format(RES_TITLES.get(resource, resource).lower()))
        return
    await db.log_treasury(clan["id"], "donate", player["vk_id"], None, resource, amount)
    await notify_clan_members(clan["id"], "📦 {} внёс {} {} в казну братчины.".format(
        player.get("name", "Кто-то"), amount, RES_TITLES.get(resource, resource).lower()))
    fresh = await db.get_clan(clan["id"])
    await send_clan_treasury(message, player, fresh)


async def handle_clan_payout(message, player, clan, sub):
    role = _clan_role(clan)
    if role not in ("leader", "officer"):
        await message.answer("Только глава и старшины распоряжаются казной.")
        return
    args = sub.split()
    if len(args) < 4 or not args[1].isdigit() or not args[3].isdigit():
        await message.answer("Формат: «братчина выдать <ID игрока> <ресурс> <количество>»,\nнапример: «братчина выдать 123456789 дерево 100».")
        return
    member_id = int(args[1])
    amount = int(args[3])
    from game.market import RESOURCE_NAMES
    aliases = {v: k for k, v in RESOURCE_NAMES.items()}
    resource = aliases.get(args[2], args[2])
    if resource not in RES_ORDER or amount <= 0:
        await message.answer("Не знаю такого ресурса.")
        return
    member_clan = await db.get_member_clan(member_id)
    if not member_clan or int(member_clan["id"]) != int(clan["id"]):
        await message.answer("Этот игрок не в твоей братчине.")
        return
    if not await db.clan_payout(clan["id"], member_id, {resource: amount}):
        await message.answer("В казне не хватает {}.".format(RES_TITLES.get(resource, resource).lower()))
        return
    await db.log_treasury(clan["id"], "payout", player["vk_id"], member_id, resource, amount)
    await notify_clan_members(clan["id"], "📤 {} выдал {} {} из казны братчины.".format(
        player.get("name", "Кто-то"), amount, RES_TITLES.get(resource, resource).lower()))
    await notify(member_id, "📦 Тебе выдано из казны: {} {}.".format(
        amount, RES_TITLES.get(resource, resource).lower()))
    fresh = await db.get_clan(clan["id"])
    await send_clan_treasury(message, player, fresh)


async def handle_clan_scroll(message, player, clan, sub):
    role = _clan_role(clan)
    if role not in ("leader", "officer"):
        await message.answer("Только глава и старшины покупают свитки братчине.")
        return
    from game.scrolls import SCROLLS
    args = sub.split()
    if len(args) < 2:
        await message.answer("Напиши: «братчина свиток <название или номер>».\nДоступны: {}".format(
            ", ".join(s.title for s in SCROLLS)))
        return
    query = " ".join(args[1:])
    s = None
    if query.isdigit() and 1 <= int(query) <= len(SCROLLS):
        s = SCROLLS[int(query) - 1]
    else:
        q = query.lower()
        s = next((x for x in SCROLLS if x.title.lower() == q or x.title.lower().startswith(q)), None)
    if not s:
        await message.answer("Нет такого свитка: {}".format(", ".join(x.title for x in SCROLLS)))
        return
    now = int(time.time())
    need = [vk for vk in await db.clan_member_ids(clan["id"])
            if not (await db.get_buff_until(vk, s.code) or 0) > now]
    if not need:
        await message.answer("У всех участников «{}» уже действует.".format(s.title))
        return
    if not await db.clan_spend_silver(clan["id"], s.cost):
        await message.answer("В казне не хватает серебра (нужно {}).".format(s.cost))
        return
    await db.log_treasury(clan["id"], "scroll", player["vk_id"], None, "silver", s.cost, s.title)
    until = now + s.hours * 3600
    for vk in need:
        await db.set_buff(vk, s.code, until)
    await notify_clan_members(clan["id"], "📜 Братчина активировала свиток «{}» ({} ч) для всех!".format(s.title, s.hours))
    await message.answer("📜 «{}» активирован для {} участников.".format(s.title, len(need)))
    fresh = await db.get_clan(clan["id"])
    await send_clan_treasury(message, player, fresh)


async def handle_clan_invite(message, player, clan, sub):
    args = sub.split()
    if len(args) < 2 or not args[1].isdigit():
        kb = Keyboard(inline=True)
        kb.row().add(Text("Назад"))
        await message.answer(
            "✉️ Приглашение\nНапиши: «братчина пригласить <ID игрока>» — игрок сразу вступит.",
            keyboard=kb.get_json())
        await db.set_menu(player["vk_id"], "clan:invite")
        return
    invitee = int(args[1])
    if invitee == int(player["vk_id"]):
        await message.answer("Себя приглашать не нужно — ты уже здесь.")
        return
    if await db.get_member_clan(invitee):
        await message.answer("Этот игрок уже в братчине.")
        return
    await db.join_clan(invitee, clan["id"])
    await notify_clan_members(clan["id"], "✉️ В братчину вступил новый участник!")
    await notify(invitee, "🤝 Тебя пригласили в братчину «{}». Напиши «братчина».".format(clan["name"]))
    await send_clan_menu(message, player, clan)


async def handle_clan_promote(message, player, clan, sub):
    args = sub.split()
    if len(args) < 3 or not args[1].isdigit():
        kb = Keyboard(inline=True)
        kb.row().add(Text("Назад"))
        await message.answer(
            "🛡 Назначение\n«братчина назначить <ID> старшина» — повысить,\n«братчина назначить <ID> дружинник» — понизить.",
            keyboard=kb.get_json())
        await db.set_menu(player["vk_id"], "clan:promote")
        return
    target = int(args[1])
    new_role = "officer" if args[2].startswith("старшин") else ("member" if args[2].startswith("дружинн") else None)
    if new_role is None:
        await message.answer("Роль: «старшина» или «дружинник».")
        return
    if target == int(player["vk_id"]):
        await message.answer("Себе роль менять не нужно.")
        return
    members = await db.clan_members_info(clan["id"])
    target_info = next((m for m in members if m["vk_id"] == target), None)
    if not target_info:
        await message.answer("Этот игрок не в твоей братчине.")
        return
    if target_info["role"] == "leader":
        await message.answer("Главу братчины менять нельзя.")
        return
    await db.set_clan_role(target, new_role)
    await notify(target, "🛡 Твоя роль в братчине: {}.".format(ROLE_TITLES[new_role]))
    await send_clan_menu(message, player, clan)


async def handle_clan_kick(message, player, clan, sub):
    args = sub.split()
    if len(args) < 2 or not args[1].isdigit():
        kb = Keyboard(inline=True)
        kb.row().add(Text("Назад"))
        await message.answer("🚫 Исключение\nНапиши: «братчина исключить <ID игрока>».", keyboard=kb.get_json())
        await db.set_menu(player["vk_id"], "clan:kick")
        return
    target = int(args[1])
    if target == int(player["vk_id"]):
        await message.answer("Сам себя не исключают — выйди через «братчина выйти».")
        return
    members = await db.clan_members_info(clan["id"])
    target_info = next((m for m in members if m["vk_id"] == target), None)
    if not target_info or target_info["role"] == "leader":
        await message.answer("Такого участника нельзя исключить.")
        return
    await db.leave_clan(target)
    await notify(target, "🚫 Тебя исключили из братчины «{}».".format(clan["name"]))
    await notify_clan_members(clan["id"], "🚫 Из братчины исключили {}".format(target_info["name"]))
    await send_clan_menu(message, player, clan)


async def handle_clan_leave(message, player, clan):
    if _clan_role(clan) == "leader":
        await message.answer("Глава не может выйти: передай власть или распусти братчину.")
        return
    await db.leave_clan(player["vk_id"])
    await notify_clan_members(clan["id"], "🚪 Из братчины вышел {}".format(player.get("name", "участник")))
    await send_clan_menu(message, player)


async def handle_clan_disband(message, player, clan, sub):
    if _clan_role(clan) != "leader":
        await message.answer("Распустить братчину может только глава.")
        return
    if "подтвердить" not in sub:
        kb = Keyboard(inline=True)
        kb.row().add(Text("братчина распустить подтвердить"))
        kb.row().add(Text("Назад"))
        await message.answer("💥 Распустить братчину «{}»? Все участники потеряют братчину. Подтверди:".format(clan["name"]), keyboard=kb.get_json())
        await db.set_menu(player["vk_id"], "clan:disband")
        return
    name = clan["name"]
    await db.disband_clan(clan["id"])
    await notify_clan_members(clan["id"], "💥 Братчина «{}» распущена.".format(name))
    await send_clan_menu(message, player)


async def _try_create_clan(message, player, name):
    name = (name or "").strip()
    if not name or len(name) > 40:
        kb = Keyboard(inline=True)
        kb.row().add(Text("Назад"))
        await message.answer("📝 Название должно быть 1–40 символов.", keyboard=kb.get_json())
        await db.set_menu(player["vk_id"], "clan:create")
        return
    if await db.get_clan_by_name(name):
        await message.answer("Такая братчина уже существует.")
        return
    try:
        await db.create_clan(player["vk_id"], name)
        await send_clan_menu(message, player)
    except Exception:
        log.exception("clan create failed")
        await message.answer("Не удалось создать братчину.")


async def begin_input(message, player, kind, prompt, keyboard=None):
    await message.answer(prompt, keyboard=keyboard)
    await db.set_menu(player["vk_id"], "input:" + kind)


async def prompt_clan_name(message, player):
    kb = Keyboard(inline=True)
    kb.row().add(Text("Назад"))
    await begin_input(message, player, "clan_name", "📝 Напиши название братчины: «братчина создать <название>» (1–40 символов).", kb.get_json())


async def handle_clan(message, player, raw):
    raw = (message.text or "").strip()
    command = norm(raw)
    sub = command[len("братчина"):].strip() if command.startswith("братчина") else command
    if sub.startswith("починить") or sub == "чинить членства":
        await handle_clan_fix_memberships(message, player)
        return
    clan = await db.get_member_clan(player["vk_id"])
    if not clan:
        if sub.startswith("создать"):
            m = re.match(r"^\s*(?:братчина\s+)?создать\s+(.+?)\s*$", raw, flags=re.IGNORECASE)
            name = m.group(1).strip() if m else ""
            if not name:
                await prompt_clan_name(message, player)
                return
            await _try_create_clan(message, player, name)
        else:
            await send_clan_menu(message, player)
        return
    role = _clan_role(clan)
    if sub == "" or sub == "меню":
        await send_clan_menu(message, player, clan)
    elif sub.startswith("казна"):
        await send_clan_treasury(message, player, clan)
    elif sub.startswith("участники"):
        await send_clan_members(message, player, clan)
    elif sub.startswith("история"):
        await send_clan_treasury_log(message, player, clan)
    elif sub.startswith("взнос"):
        await handle_clan_donate(message, player, clan, sub)
    elif sub.startswith("выдать"):
        await handle_clan_payout(message, player, clan, sub)
    elif sub.startswith("свиток"):
        await handle_clan_scroll(message, player, clan, sub)
    elif sub.startswith("выйти"):
        await handle_clan_leave(message, player, clan)
    elif sub.startswith("пригласить"):
        await handle_clan_invite(message, player, clan, sub)
    elif sub.startswith("назначить"):
        await handle_clan_promote(message, player, clan, sub)
    elif sub.startswith("исключить"):
        await handle_clan_kick(message, player, clan, sub)
    elif sub.startswith("распустить"):
        await handle_clan_disband(message, player, clan, sub)
    elif sub.startswith("сбор") or sub in ("вступить войском", "создать сбор", "отменить сбор"):
        await handle_rally(message, player, command)
    elif sub in ("предложить союз",):
        await message.answer("Напиши: «братчина союз <название братчины>».")
    elif sub == "объявить войну":
        await message.answer("Напиши: «братчина война <название братчины>».")
    elif sub == "мир":
        await message.answer("Напиши: «братчина мир <название братчины>».")
    elif sub.startswith("дипломатия"):
        await send_clan_diplomacy(message, player, clan)
    elif sub.startswith("союз"):
        await handle_clan_alliance(message, player, clan, sub)
    elif sub.startswith("война"):
        await handle_clan_war(message, player, clan, sub)
    elif sub.startswith("мир"):
        await handle_clan_peace(message, player, clan, sub)
    else:
        await send_clan_menu(message, player, clan)


async def handle_clan_fix_memberships(message, player, clan=None):
    removed = await db.cleanup_orphan_memberships(player["vk_id"])
    if removed:
        await message.answer("🧹 Членства починены: удалено повреждённых записей — {}.".format(removed))
    else:
        await message.answer("🧹 Повреждённых записей о членстве не нашлось — всё в порядке.")
    await send_clan_menu(message, player, clan)


async def top_players(limit=10):
    from game.ranks import compute_rating, title_for
    rows=[]
    for vk_id in await db.get_players_ids():
        p=await db.get_player(vk_id)
        if not p: continue
        lv=await db.get_levels(vk_id); sc=await db.get_sciences(vk_id)
        p = _as_dict(p)
        rating=compute_rating(p,lv,sc)
        rows.append((rating,p.get("city_name") or "Новое городище",p.get("name") or "Игрок"))
    rows.sort(reverse=True)
    lines=["🏆 Ратные списки", "Лучшие города мира:"]
    if not rows:
        lines.append("Пока на сервере нет игроков.")
    for i,(rating,city,name) in enumerate(rows[:limit],1):
        lines.append("{}. 🏰 {} — {}\n   ⭐ {}".format(i,city,name,rating))
    return "\n".join(lines)


# --- Background workers ---
async def build_sweeper():
    while True:
        try:
            await asyncio.sleep(5)
            done = await db.finish_buildings_due(int(time.time()))
            for vk_id, codes in done.items():                await notify(vk_id, "🏗 Стройка завершена: {}".format(", ".join(BUILDING_BY_CODE.get(code, type("Building", (), {"title": code})()).title for code in codes)))

        except asyncio.CancelledError: raise
        except Exception as exc: log.exception("build_sweeper: %s", exc)


async def training_sweeper():
    while True:
        try:
            await asyncio.sleep(5)
            # finish_trainings_due сам зачисляет войско в armies —
            # повторный add_army здесь УДВАИВАЛ найм (нанял 2 → прибавилось 4).
            for vk_id, slot, count in await db.finish_trainings_due(int(time.time())):
                await notify(vk_id, "⚔ Найм завершён: {} ×{}".format(ru_name(slot), count))
        except asyncio.CancelledError: raise
        except Exception as exc: log.exception("training_sweeper: %s", exc)


async def research_sweeper():
    while True:
        try:
            await asyncio.sleep(5)
            for vk_id, code in await db.finish_researches_due(int(time.time())):
                await db.learn_science(vk_id, code)
                await notify(vk_id, "📜 Исследование завершено: {}".format(SCIENCE_BY_CODE.get(code, type("S",(),{"title":code})()).title))
        except asyncio.CancelledError: raise
        except Exception as exc: log.exception("research_sweeper: %s", exc)


async def expedition_sweeper():
    while True:
        try:
            await asyncio.sleep(5)
            for vk_id in await db.get_players_ids():
                player = await db.get_player(vk_id)
                if player:
                    fresh, ev = await tick.collect(_as_dict(player))
                    if ev.get("expedition"):
                        _exp = ev["expedition"]
                        await notify(vk_id, __import__("game.kurgans", fromlist=["format_report"]).format_report(_exp), kind="expedition")
                        _res = []
                        if _exp.get("resources"):
                            _res.append("добыча: " + ", ".join("{} +{}".format(
                                {"wood": "дерево", "grain": "еда", "stone": "камень", "iron": "железо", "gold": "золото", "silver": "серебро"}.get(r, r), v)
                                for r, v in _exp["resources"].items()))
                        if _exp.get("silver"):
                            _res.append("серебро +{}".format(_exp["silver"]))
                        if _exp.get("artefact"):
                            _res.append("артефакт")
                        if _exp.get("losses"):
                            _res.append("потери: " + ", ".join("{} -{}".format(
                                UNIT_BY_CODE[c].title if UNIT_BY_CODE.get(c) else c, n)
                                for c, n in _exp["losses"].items()))
                        await db.add_history(vk_id, "expedition", "⛏",
                                             "Экспедиция «{}»".format(_exp.get("title", "курган")),
                                             "; ".join(_res) if _res else "курган пуст")
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.exception("expedition_sweeper: %s", exc)


async def scout_sweeper():
    while True:
        try:
            await asyncio.sleep(5)
            for vk_id, x, y in await db.finish_scouts_due(int(time.time())):
                report = await build_scout_report(vk_id, x, y)
                await notify(vk_id, report, kind="scout")
        except asyncio.CancelledError: raise
        except Exception as exc: log.exception("scout_sweeper: %s", exc)


async def _patrol_kurgans(vk_id, locations, cx, cy) -> int:
    """Сколько курганов принесёт патруль: доля локаций 10×10 (0.13–0.25),
    потолок KURGAN_PATROL_MAX. Для 30×30 (49 локаций) это 6–12 курганов,
    а не 2–4 с каждой локации."""
    existing = await db.get_discoveries(vk_id)
    occupied = {(int(d["x"]), int(d["y"])) for d in existing}
    target = max(1, min(config.KURGAN_PATROL_MAX,
                        int(len(locations) * random.uniform(config.KURGAN_PATROL_MIN_RATE,
                                                            config.KURGAN_PATROL_MAX_RATE))))
    # Лимит активных курганов: генерируем только свободные слоты и
    # срезаем переполнение старых находок (на случай уже накопленного хвоста).
    slots = max(0, config.MAX_ACTIVE_KURGANS - len(existing))
    target = min(target, slots)
    found = 0
    loc_list = list(locations)
    for _ in range(target):
        lx, ly = random.choice(loc_list)
        for _attempt in range(20):
            nx = random.randint(lx, min(worldmap.SIZE - 1, lx + worldmap.LOCATION_SIZE - 1))
            ny = random.randint(ly, min(worldmap.SIZE - 1, ly + worldmap.LOCATION_SIZE - 1))
            if (nx, ny) not in occupied and (nx, ny) != (cx, cy):
                break
        else:
            continue
        await db.add_discovery(vk_id, nx, ny, random.choices([1, 2, 3], weights=[6, 3, 1])[0])
        occupied.add((nx, ny))
        found += 1
    await db.trim_discoveries(vk_id, config.MAX_ACTIVE_KURGANS)
    return found


async def _patrol_finds(vk_id, locations) -> list:
    """Случайные находки патруля: клад, припасы или серебро (максимум 3).

    Каждая локация 10×10 в охвате даёт шанс на находку — активная игра
    вознаграждается, даже если новых курганов не попалось.
    """
    finds = []
    for _lx, _ly in locations:
        if random.random() >= 0.30:
            continue
        roll = random.random()
        if roll < 0.45:
            gold = random.randint(80, 220)
            await db.apply_loot(vk_id, {"gold": gold})
            finds.append("🗺 Клад разбойников: золото +{}".format(gold))
        elif roll < 0.80:
            res = random.choice(["wood", "stone", "iron"])
            amt = random.randint(60, 160)
            await db.apply_loot(vk_id, {res: amt})
            finds.append("⛏ {}: {} +{}".format(
                {"wood": "Заросли кедра", "stone": "Каменная осыпь", "iron": "Железная жила"}[res],
                RES_TITLES[res], amt))
        else:
            silver = random.randint(2, 8)
            await db.apply_loot(vk_id, {"silver": silver})
            finds.append("🏺 Древняя ладья: серебро +{}".format(silver))
        if len(finds) >= 3:
            break
    return finds


async def patrol_sweeper():
    while True:
        try:
            await asyncio.sleep(5)
            for vk_id, x, y in await db.finish_patrols_due(int(time.time())):
                levels = await db.get_levels(vk_id)
                radius = patrol_radius(levels.get("scout_guild", {}).get("level", 1))
                # Охват разбит на непересекающиеся локации 10×10:
                # каждая полностью исследованная локация даёт 2–4 кургана.
                x0 = max(0, x - radius)
                y0 = max(0, y - radius)
                x1 = min(worldmap.SIZE - 1, x + radius)
                y1 = min(worldmap.SIZE - 1, y + radius)
                locations = {
                    (lx, ly)
                    for lx in range(x0, x1 + 1, worldmap.LOCATION_SIZE)
                    for ly in range(y0, y1 + 1, worldmap.LOCATION_SIZE)
                }
                found = await _patrol_kurgans(vk_id, locations, x, y)
                finds = await _patrol_finds(vk_id, locations)
                msg = "🔍 Разведка завершена: найдено новых курганов: {}. Новые точки нанесены на карту.".format(found)
                if finds:
                    msg += "\n🎁 Находки патруля:\n" + "\n".join("• " + f for f in finds)
                await notify(vk_id, msg)
        except asyncio.CancelledError: raise
        except Exception as exc: log.exception("patrol_sweeper: %s", exc)


async def spy_sweeper():
    """Лазутчики возвращаются: доклад о цели или гибель от Тайной службы."""
    while True:
        try:
            await asyncio.sleep(5)
            for vk_id, x, y in await db.finish_spy_missions_due(int(time.time())):
                target = await db.get_city_at(x, y)
                if not target:
                    await notify(vk_id, "🕵 Лазутчики вернулись с ({},{}): там глушь — жилья нет.".format(x, y))
                    continue
                tlevels = await db.get_levels(target["vk_id"])
                anti = tlevels.get("antispy_guild", {}).get("level", 0)
                if anti and random.random() < antispy_catch_chance(anti):
                    await notify(vk_id, "🕵 Лазутчики не вернулись с ({},{}): их перехватила Тайная служба противника.".format(x, y))
                    await notify(target["vk_id"], "🗝 Твоя Тайная служба поймала чужих лазутчиков у ({},{}).".format(x, y))
                    continue
                army = await db.get_army(target["vk_id"])
                learned = await db.get_sciences(target["vk_id"])
                from game.estates import attack_power
                from game.raids import defense_power
                atk = attack_power(army, learned)
                defense = defense_power(army, tlevels.get("chastokol", {}).get("level", 0), learned=learned)
                unit_lines = ["  • {}: {}".format(UNIT_BY_CODE.get(slot).title if UNIT_BY_CODE.get(slot) else slot, count)
                              for slot, count in army.items() if count]
                granaries = storage_cap(tlevels.get("kleti", {}).get("level", 0))
                town_level = tlevels.get("gorodishe", {}).get("level", 0)
                lines = ["🕵 Лазутчики вернулись с ({},{}):".format(x, y),
                         "🏰 «{}» — {}: {}".format(target["city_name"] or "Городище",
                                                    target["name"], target["nation"]),
                         "🏛 Городище: ур. {}".format(town_level),
                         "⚔ Войско по родам:", *unit_lines,
                         "⚔ Всего: {} (атака ~{}, оборона ~{})".format(sum(army.values()), atk, round(defense)),
                         "🌾 Амбары: {}".format(granaries)]
                if anti:
                    lines.append("🗝 Тайная служба противника настороже (ур. {}) — отчёт примерный.".format(anti))
                await notify(vk_id, "\n".join(lines))
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.exception("spy_sweeper: %s", exc)


async def wild_estate_sweeper():
    """Дикие владения — общие объекты карты, как курганы и лагеря.

    Держит численность у бюджета: когда старые владения истекают или их
    захватывают, на карте появляются новые.
    """
    while True:
        try:
            await asyncio.sleep(300)
            await _replenish_wild_estates()
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.exception("wild_estate_sweeper: %s", exc)


async def _replenish_wild_estates():
    """Добирает дикие владения до бюджета: не более трёх в локации 10×10,
    не на занятые клетки (города, лагеря, владения), варницы — редко (≤ 5)."""
    from game.estates import ESTATE_TYPES

    budget = getattr(db, "WILD_ESTATE_BUDGET", 100) or 100
    now = int(time.time())
    await db.cleanup_estate_location_overflow()
    missing = budget - await db.count_wild_estates(now)
    if missing <= 0:
        return
    occupied = set()
    occupied.update(tuple(v) for v in (await db.get_all_city_coords()).values())
    occupied.update((c["x"], c["y"]) for c in await db.get_camps())
    common = [e for e in ESTATE_TYPES if e.resource != "silver"]
    silver_types = [e for e in ESTATE_TYPES if e.resource == "silver"]
    silver_now = await db.count_wild_silver_estates(now)
    silver_cap = 5
    silver_here = 0
    spawned = 0
    attempts = 0
    while spawned < missing and attempts < 200:
        attempts += 1
        lx = random.randrange(0, worldmap.SIZE, worldmap.LOCATION_SIZE)
        ly = random.randrange(0, worldmap.SIZE, worldmap.LOCATION_SIZE)
        x = random.randint(lx, min(worldmap.SIZE - 1, lx + worldmap.LOCATION_SIZE - 1))
        y = random.randint(ly, min(worldmap.SIZE - 1, ly + worldmap.LOCATION_SIZE - 1))
        if (x, y) in occupied:
            continue
        is_silver = (silver_now + silver_here < silver_cap) and random.random() < 0.04
        estate_type = random.choice(silver_types) if is_silver else random.choice(common)
        tier = random.choices([1, 2, 3], weights=[5, 3, 1])[0]
        expires_at = now + random.randint(7, 30) * 86400
        eid = await db.create_wild_estate(x, y, estate_type.code, tier, expires_at)
        if eid:
            occupied.add((x, y))
            if is_silver:
                silver_here += 1
            spawned += 1
    if spawned:
        log.info("wild estates replenished: +%d, active: %d", spawned, await db.count_wild_estates(now))


async def estate_expiry_sweeper():
    while True:
        try:
            await asyncio.sleep(30)
            expired = await db.expire_estates(int(time.time()))
            for item in expired:
                for slot, count in item["army"].items(): await db.add_army(item["vk_id"], slot, count)
                await notify(item["vk_id"], "🏞 Владение ({}, {}) истекло; гарнизон вернулся домой.".format(item["x"], item["y"]))
        except asyncio.CancelledError: raise
        except Exception as exc: log.exception("estate_expiry_sweeper: %s", exc)


async def march_sweeper():
    while True:
        try:
            await asyncio.sleep(5)
            for march in await db.finish_marches_due(int(time.time())):
                if march.get("kind") == "reinforce":
                    await station_garrison(march)
                elif march.get("kind") == "estate_garrison":
                    estate = await db.get_estate_at(march["x"], march["y"])
                    if estate and estate.get("vk_id") == march["vk_id"]: await db.add_garrison(march["vk_id"], march["x"], march["y"], march["army"])
                    else:
                        for slot,count in march["army"].items(): await db.add_army(march["vk_id"],slot,count)
                elif march.get("kind") == "estate_capture":
                    await handle_estate_capture_arrival(march)
                else: await resolve_march(march)
        except asyncio.CancelledError: raise
        except Exception as exc: log.exception("march_sweeper: %s", exc)


async def handle_estate_capture_arrival(march):
    estate = await db.get_estate_at(march["x"], march["y"])
    player = await db.get_player(march["vk_id"])
    if not estate or not player:
        for slot,count in march["army"].items(): await db.add_army(march["vk_id"],slot,count)
        return
    from game.estates import CAPTURE_TIERS, resolve_player_capture, TYPE_BY_CODE, format_capture
    tier = CAPTURE_TIERS[min(2, max(0, estate.get("tier", 1)-1))]
    defender = {}
    for g in await db.get_garrisons_at(march["x"], march["y"]):
        for slot,count in g.get("army", {}).items(): defender[slot] = defender.get(slot,0)+count
    owner = estate.get("vk_id")
    if owner:
        defender_player = await db.get_player(owner)
        defender.update(await db.get_army(owner))
    report = resolve_player_capture(tier, march["army"], defender)
    for slot, loss in report.get("losses", {}).items(): march["army"][slot] = max(0, march["army"].get(slot,0)-loss)
    if report.get("won"):
        if owner:
            claimed = await db.transfer_estate(estate["id"], owner, march["vk_id"])
        else:
            claimed = await db.claim_estate(estate["id"], march["vk_id"])
        if claimed:
            await db.delete_garrisons_at(march["x"], march["y"])
        else:
            report["won"] = False
            report["guard"] = max(report.get("guard", 0), 1)
    for slot,count in march["army"].items():
        if count: await db.add_army(march["vk_id"],slot,count)
    await notify(march["vk_id"], format_capture(report, TYPE_BY_CODE.get(estate.get("type"), type("T",(),{"title":"владение"})()).title))
    _title = TYPE_BY_CODE.get(estate.get("type"), type("T", (), {"title": "владение"})()).title
    _verdict = "захвачено" if report.get("won") else "не захвачено"
    _res = ""
    if report.get("losses"):
        _res = "; потери: " + ", ".join("{} -{}".format(UNIT_BY_CODE[c].title if UNIT_BY_CODE.get(c) else c, n)
                                      for c, n in report["losses"].items())
    await db.add_history(march["vk_id"], "estate_capture", "🏞",
                         "Владение «{}» ({},{}) {}".format(_title, march["x"], march["y"], _verdict), _res)


async def station_garrison(march):
    city = await db.get_city_at(march["x"], march["y"])
    if city:
        await db.add_garrison(march["vk_id"], march["x"], march["y"], march["army"])
        await notify(march["vk_id"], "🛡 Подмога прибыла в город.")
    else:
        for slot,count in march["army"].items(): await db.add_army(march["vk_id"],slot,count)
        await notify(march["vk_id"], "🛡 Город исчез; войско вернулось домой.")


async def resolve_camp_destroy(march):
    """Прибытие к лагерю: бой с охраной, при победе лагерь исчезает."""
    from game.battle import split_army, resolve_pvp
    from game.raids import camp_guards, camp_loot
    camp = await db.get_camp_at(march["x"], march["y"])
    player = await db.get_player(march["vk_id"])
    if not player:
        return
    if not camp:
        for slot, count in march["army"].items():
            await db.add_army(march["vk_id"], slot, count)
        await notify(march["vk_id"], "🔥 Лагерь ({},{}) уже разорён — войско вернулось домой.".format(march["x"], march["y"]))
        return
    combat, support = split_army(march["army"])
    guards = camp_guards(camp["power"])
    learned = await db.get_sciences(march["vk_id"])
    report = resolve_pvp(
        combat, support, {"melee": guards}, 0,
        atk_learned=learned,
        def_resources=camp_loot(camp["power"]),
        loot_share=1.0,
    )
    # Лекари вытаскивают раненых из потерь — остальное гибнет насовсем.
    from game.battle import apply_wounds
    report["losses_a"], report["saved_a"] = apply_wounds(report["losses_a"], march["army"])
    for slot, loss in report["losses_a"].items():
        march["army"][slot] = max(0, march["army"].get(slot, 0) - loss)
    for slot, count in march["army"].items():
        if count:
            await db.add_army(march["vk_id"], slot, count)
    res = ""
    if report.get("losses_a"):
        res = "; потери: " + ", ".join("{} -{}".format(UNIT_BY_CODE[c].title if UNIT_BY_CODE.get(c) else c, n)
                                       for c, n in report["losses_a"].items())
    if report["won"]:
        await db.remove_camp(camp["id"])
        loot = camp_loot(camp["power"])
        tithe = await db.apply_robbery_loot(march["vk_id"], loot)
        lines = ["🔥 Лагерь ватаги ({},{}) разорён!".format(march["x"], march["y"]),
                 "  Наши: {} против охраны {}.".format(report["power_a"], report["power_d"])]
        if report["losses_a"]:
            lines.append("  ⚰ Потери: {}.".format(", ".join(
                "{} -{}".format(UNIT_BY_CODE[c].title, n) for c, n in report["losses_a"].items())))
        if report.get("saved_a"):
            lines.append("  💚 Лекари выходили раненых: {}.".format(", ".join(
                "{} +{}".format(UNIT_BY_CODE[c].title, n) for c, n in report["saved_a"].items())))
        lines.append("  📦 Добыча: {}.".format(", ".join(
            "{} +{}".format(RES_TITLES.get(r, r), v) for r, v in loot.items())))
        if tithe:
            lines.append("  💰 Десятина в казну братчины: {}.".format(", ".join(
                "{} ×{}".format(RES_TITLES.get(r, r), v) for r, v in tithe.items())))
        camp_full = "\n".join(lines)
        camp_id = await db.add_history(march["vk_id"], "camp_destroy", "🔥",
                                       "Лагерь ватаги ({},{}) разорён".format(march["x"], march["y"]),
                                       res, full=camp_full)
        await notify_battle(march["vk_id"], camp_full, camp_id)
    else:
        camp_lose = "🔥 Лагерь ватаги ({},{}) устоял: охрана {} против наших {}. Войско отступило с потерями.".format(
            march["x"], march["y"], report["power_d"], report["power_a"])
        await db.add_history(march["vk_id"], "camp_destroy", "🔥",
                             "Лагерь ватаги ({},{}) устоял".format(march["x"], march["y"]),
                             res, full=camp_lose)
        await notify_battle(march["vk_id"], camp_lose)


def _history_battle_result(report: dict) -> str:
    """Краткое резюме боя для летописи."""
    from game.battle import format_for_attacker as _f
    parts = []
    if report.get("loot"):
        loot = ", ".join("{} +{}".format(RES_TITLES.get(r, r), v) for r, v in report["loot"].items())
        parts.append("добыча: {}".format(loot))
    if report.get("slaves"):
        parts.append("полон: {} ({} золота)".format(report["slaves"], report.get("slave_gold", 0)))
    if report.get("losses_a"):
        lost = ", ".join("{} -{}".format(UNIT_BY_CODE[c].title if UNIT_BY_CODE.get(c) else c, n)
                          for c, n in report["losses_a"].items())
        parts.append("потери: {}".format(lost))
    return "; ".join(parts) if parts else ""


async def resolve_sortie(march):
    city = await db.get_city_at(march["x"], march["y"])
    siege = await db.get_siege_for_target(city["vk_id"]) if city else None
    if not city or not siege:
        for slot, count in march["army"].items():
            if count: await db.add_army(march["vk_id"], slot, count)
        return
    from game.battle import split_army, resolve_pvp, format_for_attacker
    sortie_army = dict(march["army"])
    attackers, support = split_army(sortie_army)
    besiegers, besieger_support = split_army(siege["army"])
    report = resolve_pvp(attackers, support, besiegers, 0, march_kind="sortie", atk_power_mult=1.05)
    from game.battle import apply_wounds
    report["losses_a"], report["saved_a"] = apply_wounds(report["losses_a"], sortie_army)
    for slot, loss in report["losses_a"].items():
        sortie_army[slot] = max(0, sortie_army.get(slot, 0) - loss)
    for slot, count in sortie_army.items():
        if count: await db.add_army(city["vk_id"], slot, count)
    if report["won"]:
        await db.update_siege(siege["id"], status="broken")
        for slot, count in siege["army"].items():
            if count: await db.add_army(siege["attacker_vk_id"], slot, count)
        await notify(city["vk_id"], "🏹 Вылазка удалась — осада снята.")
    else:
        await notify(city["vk_id"], "🛡 Вылазка отбита — осада продолжается.")
    s_text = format_for_attacker(report, city["city_name"], city["name"])
    s_id = await db.add_history(siege["attacker_vk_id"], "sortie", "⚔",
                                "Вылазка на «{}» — {}".format(city["city_name"], "поражение" if report.get("won") else "победа"),
                                _history_battle_result(report), full=s_text)
    await notify_battle(siege["attacker_vk_id"], s_text, s_id)



async def resolve_relief(march):
    city = await db.get_city_at(march["x"], march["y"])
    siege = await db.get_siege_for_target(city["vk_id"]) if city else None
    if not city or not siege:
        for slot, count in march["army"].items():
            if count: await db.add_army(march["vk_id"], slot, count)
        return
    from game.battle import split_army, resolve_pvp, format_for_attacker
    relief, support = split_army(march["army"])
    besiegers, _ = split_army(siege["army"])
    report = resolve_pvp(relief, support, besiegers, 0, march_kind="relief")
    if report["won"]:
        await db.update_siege(siege["id"], status="broken")
        for slot, count in siege["army"].items():
            if count: await db.add_army(siege["attacker_vk_id"], slot, count)
        await notify(city["vk_id"], "🕊 Деблокада удалась — осада снята.")
    else:
        await notify(city["vk_id"], "🔥 Деблокада не удалась — осада продолжается.")
    for slot, count in march["army"].items():
        if count: await db.add_army(march["vk_id"], slot, count)


async def start_siege_from_march(march):
    target = await db.get_city_at(march["x"], march["y"])
    if not target or int(target["vk_id"]) == int(march["vk_id"]):
        for slot, count in march["army"].items():
            if count: await db.add_army(march["vk_id"], slot, count)
        return
    existing = await db.get_siege_for_target(target["vk_id"])
    if existing:
        for slot, count in march["army"].items():
            if count: await db.add_army(march["vk_id"], slot, count)
        await notify(march["vk_id"], "⚔ Город уже осаждён. Твоя рать вернулась домой.")
        return
    now = int(time.time())
    ends_at = now + 6 * 3600
    await db.create_siege(march["vk_id"], target["vk_id"], march["x"], march["y"], march["army"], now, ends_at, 100)
    # Первый контакт остаётся обычным боем для совместимости с текущими
    # походами; при победе состояние осады продолжает жить до срока/припасов.
    await notify(march["vk_id"], "⚔ Осада городища «{}» началась. Запас припасов рассчитан на 6 часов.".format(target["city_name"]))
    await notify(target["vk_id"], "🔥 Твоё городище «{}» осаждено войском с ({},{}).".format(target["city_name"], march["x"], march["y"]))


async def resolve_march(march):
    if march.get("kind") == "camp_destroy":
        await resolve_camp_destroy(march)
        return
    if march.get("kind") == "sortie":
        await resolve_sortie(march)
        return
    if march.get("kind") == "relief":
        await resolve_relief(march)
        return
    target = await db.get_city_at(march["x"], march["y"])
    player = await db.get_player(march["vk_id"])
    if not player:
        return
    if not target or int(target["vk_id"]) == int(march["vk_id"]):
        for slot,count in march["army"].items(): await db.add_army(march["vk_id"],slot,count)
        return
    from game.battle import split_army, resolve_pvp, format_for_attacker, format_for_defender
    from game.military import march_type
    kind = march.get("kind") or "attack"
    mt = march_type(kind)
    if kind == "siege":
        existing = await db.get_siege_for_target(target["vk_id"])
        if existing:
            for slot, count in march["army"].items():
                if count: await db.add_army(march["vk_id"], slot, count)
            await notify(march["vk_id"], "⚔ Город уже осаждён. Рать вернулась домой.")
            return
    combat, support = split_army(march["army"])
    # Оборона города: своё войско + гарнизоны подмоги.
    defender = await db.get_army(target["vk_id"])
    garrisons = await db.get_garrisons_at(march["x"], march["y"])
    defender_contingents = [{"owner_vk_id": target["vk_id"], "army": dict(defender)}]
    for g in garrisons:
        g_army = dict(g.get("army", {}))
        defender_contingents.append({"owner_vk_id": g["owner_vk_id"], "garrison_id": g["id"], "army": g_army})
        for slot, count in g_army.items():
            defender[slot] = defender.get(slot, 0) + count
    tlevels = await db.get_levels(target["vk_id"])
    atk_learned = await db.get_sciences(march["vk_id"])
    def_learned = await db.get_sciences(target["vk_id"])
    # Война братчин: атака против воюющей братчины усилена.
    war_bonus = 1.0
    pclan = await db.get_member_clan(march["vk_id"])
    tclan = await db.get_member_clan(target["vk_id"])
    if pclan and tclan and int(pclan["id"]) != int(tclan["id"]):
        rel = await db.get_diplomacy(pclan["id"], tclan["id"])
        if rel and rel["kind"] == "war":
            war_bonus = config.WAR_ATTACK_BONUS
    share = min(0.5, mt.loot_share + (0.10 if "osadnoe" in atk_learned else 0.0))
    tgt_dict = dict(target)
    report = resolve_pvp(
        combat, support, defender,
        tlevels.get("chastokol", {}).get("level", 0),
        atk_learned=atk_learned,
        def_resources={k: tgt_dict[k] for k in RES_ORDER if k in tgt_dict},
        def_detinets=tlevels.get("detinets", {}).get("level", 0),
        def_learned=def_learned,
        loot_share=share,
        atk_power_mult=mt.attack_multiplier * war_bonus,
        march_kind=kind,
        defender_contingents=defender_contingents,
    )
    # Лекари возвращают раненых; оборонительные контингенты уже обработаны отдельно.
    from game.battle import apply_wounds
    report["losses_a"], report["saved_a"] = apply_wounds(report["losses_a"], march["army"])
    if not defender_contingents:
        report["losses_d"], report["saved_d"] = apply_wounds(report["losses_d"], defender)
    for slot, loss in report["losses_a"].items():
        march["army"][slot] = max(0, march["army"].get(slot, 0) - loss)
    # Лучшая рать не возвращается домой: она обкладывает городище осадой.
    if not (kind == "siege" and report.get("won")):
        for slot, count in march["army"].items():
            if count: await db.add_army(march["vk_id"], slot, count)
    # Потери и лечение общей обороны уже равномерно разделены движком.
    for contingent in defender_contingents:
        owner = contingent["owner_vk_id"]
        losses = contingent.get("losses", {})
        if "garrison_id" in contingent:
            garrison = next(g for g in garrisons if g["id"] == contingent["garrison_id"])
            garrison_army = garrison.get("army", {})
            for slot, lost in losses.items():
                garrison_army[slot] = max(0, garrison_army.get(slot, 0) - lost)
                if not garrison_army[slot]:
                    garrison_army.pop(slot, None)
            await db.update_garrison_army(garrison["id"], garrison_army)
        else:
            await db.apply_losses(owner, losses)
    tithe = {}
    if report.get("loot"):
        tithe = await db.apply_robbery_loot(march["vk_id"], report["loot"])
        await db.deduct_resources(target["vk_id"], report["loot"])
    # Особые виды похода.
    if report.get("won"):
        if kind == "slaves":
            pop = tick.population(tlevels, target["population_debt"] or 0)
            slaves = min(pop, max(1, int(pop * config.SLAVE_SHARE)))
            if slaves > 0:
                await db.add_population_debt(target["vk_id"], slaves)
                await db.add_gold(march["vk_id"], slaves * config.SLAVE_GOLD_PER)
                report["slaves"] = slaves
                report["slave_gold"] = slaves * config.SLAVE_GOLD_PER
    tithe_txt = ""
    if tithe:
        tithe_txt = "\n💰 В казну братчины ушло: {}".format(
            ", ".join("{} ×{}".format(RES_TITLES[r], v) for r, v in tithe.items()))
    a_text = format_for_attacker(report, target["city_name"], target["name"]) + tithe_txt
    d_text = format_for_defender(report, target["city_name"])
    # Летопись хранит полный отчёт; уведомление несёт только его начало.
    _mt_t2 = mt.title
    a_id = await db.add_history(march["vk_id"], kind, "⚔", "{} на «{}» — {}".format(_mt_t2, target["city_name"], "победа" if report.get("won") else "поражение"),
                                _history_battle_result(report), full=a_text)
    d_id = await db.add_history(target["vk_id"], kind, "🛡", "{} на «{}» — {}".format(_mt_t2, target["city_name"], "поражение" if report.get("won") else "победа"),
                                _history_battle_result(report), full=d_text)
    await notify_battle(march["vk_id"], a_text, a_id)
    await notify_battle(target["vk_id"], d_text, d_id)
    if kind == "siege" and report.get("won"):
        now = int(time.time())
        await db.create_siege(march["vk_id"], target["vk_id"], march["x"], march["y"], march["army"], now, now + 6 * 3600, 100)
        report["siege_started"] = True
        await notify(march["vk_id"], "⚔ Городище «{}» взято в кольцо. Началась осада на срок до 6 часов.".format(target["city_name"]))
        await notify(target["vk_id"], "🔥 Вокруг городища «{}» сомкнулось осадное кольцо.".format(target["city_name"]))




async def resolve_rally(rally):
    """Дружина дошла до точки: бьёт по городу там или возвращается."""
    from game.battle import split_army, resolve_pvp, format_for_attacker, format_for_defender

    target = await db.get_city_at(rally["x"], rally["y"])
    combined = {}
    for c in rally["contributions"]:
        for slot, cnt in c["army"].items():
            combined[slot] = combined.get(slot, 0) + cnt
    if not target or int(target["vk_id"]) == int(rally["initiator"]):
        for c in rally["contributions"]:
            for slot, cnt in c["army"].items():
                if cnt > 0:
                    await db.add_army(c["vk"], slot, cnt)
        await notify_clan_members(rally["clan_id"], "🏳 Ратный сбор у ({},{}) распущен — там некому дать бой. Войско вернулось домой.".format(
            rally["x"], rally["y"]))
        return
    combat, _ = split_army(combined)
    if not combat:
        for c in rally["contributions"]:
            for slot, cnt in c["army"].items():
                if cnt > 0:
                    await db.add_army(c["vk"], slot, cnt)
        return
    learned = set()
    for c in rally["contributions"]:
        learned |= await db.get_sciences(c["vk"])
    defender = await db.get_army(target["vk_id"])
    tlevels = await db.get_levels(target["vk_id"])
    tgt_dict = dict(target)
    attacker_contingents = [{"owner_vk_id": c["vk"], "army": dict(c["army"])} for c in rally["contributions"]]
    defender_contingents = [{"owner_vk_id": target["vk_id"], "army": dict(defender)}]
    report = resolve_pvp(
        combat, {}, defender,
        tlevels.get("chastokol", {}).get("level", 0),
        atk_learned=learned,
        def_resources={k: tgt_dict[k] for k in RES_ORDER if k in tgt_dict},
        def_detinets=tlevels.get("detinets", {}).get("level", 0),
        def_learned=await db.get_sciences(target["vk_id"]),
        march_kind="rally",
        attacker_contingents=attacker_contingents,
        defender_contingents=defender_contingents,
    )
    shares = [(c["vk"], sum(c["army"].values())) for c in rally["contributions"]]
    total_units = sum(s for _, s in shares) or 1
    # Потери уже разделены движком поровну между контингентами.
    contingent_losses = report.get("contingent_losses_a") or []
    # Применяем результат к сохранённому составу каждого участника.
    for contingent in contingent_losses:
        owner = next((c for c in rally["contributions"] if int(c["vk"]) == int(contingent["owner_vk_id"])), None)
        if not owner:
            continue
        for slot, lost in contingent.get("losses", {}).items():
            owner["army"][slot] = max(0, owner["army"].get(slot, 0) - lost)
            if owner["army"].get(slot, 0) == 0:
                owner["army"].pop(slot, None)
    for c in rally["contributions"]:
        for slot, cnt in c["army"].items():
            if cnt > 0:
                await db.add_army(c["vk"], slot, cnt)
    # Добыча: каждому по доле войска; 10% с каждой доли — в казну братчины.
    total_tithe = {}
    if report.get("loot"):
        for res, amount in report["loot"].items():
            remaining = amount
            for i, (vk, share) in enumerate(shares):
                part = remaining if i == len(shares) - 1 else int(amount * share / total_units)
                remaining -= part
                if part > 0:
                    t = await db.apply_robbery_loot(vk, {res: part})
                    for r, v in t.items():
                        total_tithe[r] = total_tithe.get(r, 0) + v
        await db.deduct_resources(target["vk_id"], report["loot"])
    tithe_txt = ""
    if total_tithe:
        tithe_txt = "\n💰 В казну братчины ушло: {}".format(
            ", ".join("{} ×{}".format(RES_TITLES[r], v) for r, v in total_tithe.items()))
    r_a_text = format_for_attacker(report, target["city_name"], target["name"]) + tithe_txt
    r_d_text = format_for_defender(report, target["city_name"])
    r_title = "Ратный сбор на «{}»".format(target["city_name"])
    r_a_id = await db.add_history(rally["initiator"], "rally", "⚔", r_title + " — {}".format(
        "победа" if report.get("won") else "поражение"), _history_battle_result(report), full=r_a_text)
    r_d_id = await db.add_history(target["vk_id"], "rally", "🛡", r_title + " — {}".format(
        "поражение" if report.get("won") else "победа"), _history_battle_result(report), full=r_d_text)
    await notify_clan_members(rally["clan_id"], "⚔ Ратный сбор ударил по «{}»!\n{}".format(
        target["city_name"], _short_report(r_a_text)))
    await notify_battle(target["vk_id"], r_d_text, r_d_id)
    await notify_battle(rally["initiator"], r_a_text, r_a_id)


async def lift_siege(message, player, x, y):
    target = await db.get_city_at(int(x), int(y))
    siege = await db.get_siege_for_target(target["vk_id"]) if target else None
    if not siege or int(siege["attacker_vk_id"]) != int(player["vk_id"]):
        await message.answer("Активной осады, которую можно снять, нет.")
        return
    await db.update_siege(siege["id"], status="cancelled")
    for slot, count in siege["army"].items():
        if count:
            await db.add_army(player["vk_id"], slot, count)
    await notify(target["vk_id"], "🕊 Осадное кольцо снято: неприятельская рать отступила.")
    await message.answer("🏳 Осада снята. Рать возвращается домой.")


async def siege_sweeper():
    """Поддерживает активные осады и завершает их по сроку или припасам."""
    while True:
        try:
            await asyncio.sleep(60)
            now = int(time.time())
            for siege in await db.get_active_sieges():
                if siege["ends_at"] <= now:
                    await db.update_siege(siege["id"], status="ended")
                    for slot, count in siege["army"].items():
                        if count: await db.add_army(siege["attacker_vk_id"], slot, count)
                    await notify(siege["attacker_vk_id"], "🏳 Осада у ({},{}) завершена: припасы иссякли или истёк срок. Рать возвращается домой.".format(siege["x"], siege["y"]))
                    await notify(siege["target_vk_id"], "🛡 Осада городища снята: неприятель отступил.")
                    continue
                # Внутри осады нет автоматических боёв и расхода припасов.
                # Осада продолжается до срока или ручного снятия.
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.exception("siege_sweeper: %s", exc)


async def rally_sweeper():
    while True:
        try:
            await asyncio.sleep(5)
            for rally in await db.pop_due_rallies(int(time.time())):
                try:
                    await resolve_rally(rally)
                except Exception as exc:
                    log.exception("resolve_rally: %s", exc)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.exception("rally_sweeper: %s", exc)


async def transfer_sweeper():
    while True:
        try:
            await asyncio.sleep(10)
            for item in await db.finish_transfers_due(int(time.time())):
                target=await db.get_city_at(item["x"],item["y"])
                if target:
                    await db.apply_loot(target["vk_id"],item["res"])
                    await notify(item["vk_from"],"🐎 Караван доставлен.")
        except asyncio.CancelledError: raise
        except Exception as exc: log.exception("transfer_sweeper: %s",exc)

async def _raid_candidates(ox: int, oy: int) -> list:
    """Города в радиусе RAID_RADIUS от точки, доступные для набега."""
    from game import raids as raid_mod
    from game.scrolls import is_active as scroll_active
    candidates = []
    for vk_id in await db.get_players_ids(raid_mod.MIN_PLAYER_AGE_HOURS):
        player = _as_dict(await db.get_player(vk_id))
        if not player or player.get("map_x") is None or player.get("map_y") is None:
            continue
        if await scroll_active(vk_id, "shield"):
            continue
        if worldmap.distance(ox, oy, player["map_x"], player["map_y"]) <= raid_mod.RAID_RADIUS:
            candidates.append((vk_id, player))
    return candidates


async def _camp_raid(ox: int, oy: int, now: int) -> tuple | None:
    """Ватага из лагеря (ox,oy): выбирает случайный город в радиусе
    и возвращает параметры похода (vk_id, power, arrive_at, ox, oy)
    или None, если в радиусе никого нет."""
    from game import raids as raid_mod
    candidates = await _raid_candidates(ox, oy)
    if not candidates:
        return None
    vk_id, player = random.choice(candidates)
    levels = await db.get_levels(vk_id)
    total = sum(d.get("level", 0) for d in levels.values())
    power = raid_mod.roll_raid_power(total)
    arrive_at = now + worldmap.travel_seconds(
        ox, oy, player["map_x"], player["map_y"],
        raid_mod.TRAVEL_BASE, raid_mod.TRAVEL_PER_DIST)
    return (vk_id, power, arrive_at, ox, oy)


async def _raid_tick():
    """Один проход набегов: лагеря ватаг (спавн и набеги) + созревшие."""
    from game import raids as raid_mod
    # Новые лагеря: не больше MAX_CAMPS и только там, где есть города в радиусе.
    if (await db.camps_count()) < raid_mod.MAX_CAMPS and random.random() < raid_mod.RAID_SPAWN_CHANCE_PER_CHECK:
        ox, oy = random.randint(0, worldmap.SIZE - 1), random.randint(0, worldmap.SIZE - 1)
        candidates = await _raid_candidates(ox, oy)
        if candidates:
            totals = [sum(d.get("level", 0) for d in (await db.get_levels(vk)).values())
                      for vk, _ in candidates]
            await db.spawn_camp(ox, oy, raid_mod.roll_raid_power(max(totals)))
    # Набеги из живых лагерей: гуще население вокруг лагеря — тем чаще он грабит.
    # Дневной лимит: не больше WATAGA_RAID_MAX_PER_DAY набегов на одного игрока.
    for camp in await db.get_camps():
        density = len(await _raid_candidates(camp["x"], camp["y"]))
        if random.random() < raid_mod.camp_raid_chance(density):
            raid = await _camp_raid(camp["x"], camp["y"], int(time.time()))
            if raid:
                vk_id = raid[0]
                if await db.count_recent_wataga_raids(vk_id, 24 * 3600) >= config.WATAGA_RAID_MAX_PER_DAY:
                    continue
                await db.log_raid(vk_id, 0, camp["x"], camp["y"])
                await db.schedule_raid(*raid)
                target_p = await db.get_player(vk_id)
                eta = fmt_duration(max(0, raid[2] - int(time.time())))
                await notify(
                    vk_id,
                    "🔥 Ватага из лагеря ({},{}) выступила на «{}»! "
                    "Сила ~{}. Прибудет через {}. Успей усилить оборону или разори лагерь: «разорить лагерь {} {}».".format(
                        camp["x"], camp["y"], target_p["city_name"] if target_p else "город",
                        raid[1], eta, camp["x"], camp["y"]),
                    kind="raid",
                )
    # Созревшие набеги: оборона города против ватаги.
    for _rid, vk_id, power in await db.pop_due_raids(int(time.time())):
        player = await db.get_player(vk_id)
        if not player:
            continue
        levels = await db.get_levels(vk_id)
        army = await db.get_army(vk_id)
        learned = await db.get_sciences(vk_id)
        defense = raid_mod.defense_power(
            army,
            levels.get("chastokol", {}).get("level", 0),
            detinets_level=levels.get("detinets", {}).get("level", 0),
            learned=learned,
        )
        report = raid_mod.resolve_raid(power, defense)
        fresh = await db.apply_raid_result(vk_id, report)
        await notify(vk_id, raid_mod.format_raid(report, player["city_name"]))
        _v = "отбит" if report["won"] else "разграблен"
        await db.add_history(vk_id, "raid", "🔥",
                             "Набег ватаги на «{}» — {}".format(player["city_name"], _v),
                             "ватага {} против обороны {}".format(report["raid_power"], report["defense"]))
        if fresh.get("lost_estate"):
            await notify(vk_id, "🏞 Ватага разорила одно из твоих внешних владений.")


async def raid_sweeper():
    from game import raids as raid_mod
    while True:
        try:
            await asyncio.sleep(raid_mod.RAID_CHECK_INTERVAL_SEC)
            await _raid_tick()
        except asyncio.CancelledError: raise
        except Exception as exc: log.exception("raid_sweeper: %s", exc)


async def backup_sweeper():
    while True:
        try:
            await asyncio.sleep(1800)
            path=Path("data/backups"); path.mkdir(parents=True,exist_ok=True)
            await db.backup_to(str(path / ("game_" + time.strftime("%Y%m%d_%H%M") + ".db")))
            backups=sorted(path.glob("game_*.db"))
            for old in backups[:-10]: old.unlink(missing_ok=True)
        except asyncio.CancelledError: raise
        except Exception as exc: log.exception("backup_sweeper: %s",exc)


async def market_sweeper():
    """Лоты рынка живут максимум 48 часов, потом снимаются (остаток возвращается)."""
    while True:
        try:
            await asyncio.sleep(3600)
            expired = await db.expire_market_orders()
            if expired:
                log.info("market_sweeper: %s лотов истекло и снято", expired)
        except asyncio.CancelledError: raise
        except Exception as exc: log.exception("market_sweeper: %s", exc)


# --- Bot startup ---
load_dotenv()
TOKEN = os.getenv("VK_TOKEN") or os.getenv("TOKEN")
GROUP_ID = int(os.getenv("VK_GROUP_ID", "0"))
bot = Bot(token=TOKEN) if TOKEN else None
if bot is not None and GROUP_ID:
    bot.polling.group_id = GROUP_ID
    bot.on.message()(dispatcher)


class ShimMsg:
    def __init__(self, from_id, text): self.from_id, self.text = from_id, text
    async def answer(self, text, **kwargs): return None


async def poll_loop():
    if bot is None:
        log.error("VK_TOKEN is not configured")
        return
    runner = getattr(bot, "run_polling", None) or getattr(bot, "run_forever", None)
    if runner is not None:
        # В VKBottle 4 run_polling сам запускает polling и не требует
        # ручного get_long_poll_server; fallback используется только в старых API.
        result = runner()
        if hasattr(result, "__await__"):
            await result
        return
    # VKBottle 4 fallback: own long-poll loop, with explicit group_id.
    server = await bot.api.groups.get_long_poll_server(GROUP_ID)
    async with aiohttp.ClientSession() as session:
        ts = server.ts
        while True:
            url = "https://{}/{}".format(server.server, "?act=a_check&key={}&ts={}&wait=25".format(server.key, ts))
            async with session.get(url, timeout=40) as response:
                payload = await response.json()
            ts = payload.get("ts", ts)
            for event in payload.get("updates", []):
                if event.get("type") != "message_new":
                    continue
                obj = event.get("object", {})
                await dispatcher(ShimMsg(obj.get("from_id"), obj.get("text", "")))


async def main():
    acquire_instance_lock()
    BOT_PID_PATH.write_text(str(os.getpid()), encoding="ascii")
    tasks = []
    try:
        await db.init_db()
        workers = [build_sweeper, training_sweeper, research_sweeper, expedition_sweeper, scout_sweeper, patrol_sweeper, spy_sweeper, estate_expiry_sweeper, wild_estate_sweeper, march_sweeper, siege_sweeper, rally_sweeper, raid_sweeper, transfer_sweeper, market_sweeper, backup_sweeper]
        tasks = [asyncio.create_task(worker(), name=worker.__name__) for worker in workers]
        log.info("Бот запущен, слушаю события...")
        await poll_loop()
    finally:
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        BOT_PID_PATH.unlink(missing_ok=True)
        release_instance_lock()


if __name__ == "__main__":
    asyncio.run(main())
