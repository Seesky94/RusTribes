"""Схема БД: CREATE TABLE, миграции, аудит целостности.
Отделено от запросов (db_queries); db.py остаётся фасадом.
"""
import json
import time

import aiosqlite

from game.buildings import BUILDINGS


def _path() -> str:
    """Актуальный путь к БД: читаем из фасада db (его правят тесты)."""
    import db
    return db.DB_PATH


_CREATE_PLAYERS = """
CREATE TABLE IF NOT EXISTS players (
    vk_id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    nation TEXT NOT NULL,
    gold INTEGER NOT NULL,
    wood INTEGER NOT NULL,
    grain INTEGER NOT NULL,
    stone INTEGER NOT NULL,
    iron INTEGER NOT NULL,
    silver INTEGER NOT NULL,
    -- Сколько серебра игрок добыл за всю службу. Рейтинг считает именно это,
    -- а не остаток: трата на свиток или выкуп витязя не должна ронять славу.
    silver_earned INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
"""

_CREATE_BUILDINGS = """
CREATE TABLE IF NOT EXISTS buildings (
    vk_id INTEGER NOT NULL,
    code TEXT NOT NULL,
    level INTEGER NOT NULL DEFAULT 0,
    target_level INTEGER,
    ready_at INTEGER,
    PRIMARY KEY (vk_id, code)
);
"""

_CREATE_ARMIES = """
CREATE TABLE IF NOT EXISTS armies (
    vk_id INTEGER NOT NULL,
    slot TEXT NOT NULL,
    count INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (vk_id, slot)
);
"""

_CREATE_TRAININGS = """
CREATE TABLE IF NOT EXISTS trainings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    vk_id INTEGER NOT NULL,
    slot TEXT NOT NULL,
    count INTEGER NOT NULL,
    ready_at INTEGER NOT NULL
);
"""

_CREATE_SCIENCES = """
CREATE TABLE IF NOT EXISTS sciences (
    vk_id INTEGER NOT NULL,
    code TEXT NOT NULL,
    PRIMARY KEY (vk_id, code)
);
"""

_CREATE_RESEARCHES = """
CREATE TABLE IF NOT EXISTS researches (
    vk_id INTEGER PRIMARY KEY,
    code TEXT NOT NULL,
    ready_at INTEGER NOT NULL
);
"""

_CREATE_EXPEDITIONS = """
CREATE TABLE IF NOT EXISTS expeditions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    vk_id INTEGER NOT NULL,
    tier INTEGER NOT NULL,
    ready_at INTEGER NOT NULL,
    army_json TEXT NOT NULL DEFAULT '{}',
    x INTEGER,
    y INTEGER,
    created_at INTEGER NOT NULL DEFAULT 0
);
"""

_CREATE_ARTEFACTS = """
CREATE TABLE IF NOT EXISTS artefacts (
    vk_id INTEGER NOT NULL,
    code TEXT NOT NULL,
    count INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (vk_id, code)
);
"""

_CREATE_ESTATES = """
CREATE TABLE IF NOT EXISTS estates (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    vk_id INTEGER NOT NULL,
    type TEXT NOT NULL,
    tier INTEGER NOT NULL,
    x INTEGER,
    y INTEGER,
    expires_at INTEGER,
    garrison_json TEXT NOT NULL DEFAULT '{}'
);
"""

_CREATE_RAIDS = """
CREATE TABLE IF NOT EXISTS raids (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    vk_id INTEGER NOT NULL,
    power INTEGER NOT NULL,
    arrive_at INTEGER NOT NULL,
    x INTEGER NOT NULL DEFAULT 0,
    y INTEGER NOT NULL DEFAULT 0
);
"""

_CREATE_CAMPS = """
CREATE TABLE IF NOT EXISTS camps (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    x INTEGER NOT NULL,
    y INTEGER NOT NULL,
    power INTEGER NOT NULL,
    created_at INTEGER NOT NULL
);
"""

_CREATE_SITES = """
CREATE TABLE IF NOT EXISTS sites (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL,
    x INTEGER NOT NULL,
    y INTEGER NOT NULL,
    guards INTEGER NOT NULL DEFAULT 0,
    loot_json TEXT NOT NULL DEFAULT '{}',
    science INTEGER NOT NULL DEFAULT 0,
    gold INTEGER NOT NULL DEFAULT 0,
    expires_at INTEGER NOT NULL,
    created_at INTEGER NOT NULL
);
"""

_CREATE_SCOUTS = """
CREATE TABLE IF NOT EXISTS scouts (
    vk_id INTEGER PRIMARY KEY,
    x INTEGER NOT NULL,
    y INTEGER NOT NULL,
    ready_at INTEGER NOT NULL
);
"""

_CREATE_MARCHES = """
CREATE TABLE IF NOT EXISTS marches (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    vk_id INTEGER NOT NULL,
    x INTEGER NOT NULL,
    y INTEGER NOT NULL,
    army_json TEXT NOT NULL,
    ready_at INTEGER NOT NULL,
    kind TEXT NOT NULL DEFAULT 'attack',
    created_at INTEGER NOT NULL DEFAULT 0,
    target_kind TEXT NOT NULL DEFAULT '',
    target_id INTEGER NOT NULL DEFAULT 0,
    -- Замысел боя (game/plans.py): с ним рать вышла из города.
    plan TEXT NOT NULL DEFAULT '',
    loot_json TEXT NOT NULL DEFAULT '{}',
    alerted INTEGER NOT NULL DEFAULT 0,
    -- Заявка на строку (game.claim): до этого срока рать или обоз заняты боем,
    -- и никто другой их не тронет.
    held_until INTEGER NOT NULL DEFAULT 0
);
"""

_CREATE_TRANSFERS = """
CREATE TABLE IF NOT EXISTS transfers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    vk_from INTEGER NOT NULL,
    x INTEGER NOT NULL,
    y INTEGER NOT NULL,
    res_json TEXT NOT NULL,
    ready_at INTEGER NOT NULL,
    created_at INTEGER NOT NULL DEFAULT 0,
    kind TEXT NOT NULL DEFAULT 'transfer',
    army_json TEXT NOT NULL DEFAULT '{}',
    held_until INTEGER NOT NULL DEFAULT 0
);
"""

_CREATE_CLANS = """
CREATE TABLE IF NOT EXISTS clans (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    leader_vk_id INTEGER NOT NULL,
    gold INTEGER NOT NULL DEFAULT 0,
    wood INTEGER NOT NULL DEFAULT 0,
    grain INTEGER NOT NULL DEFAULT 0,
    stone INTEGER NOT NULL DEFAULT 0,
    iron INTEGER NOT NULL DEFAULT 0,
    silver INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
"""

_CREATE_CLAN_MEMBERS = """
CREATE TABLE IF NOT EXISTS clan_members (
    vk_id INTEGER PRIMARY KEY,
    clan_id INTEGER NOT NULL,
    role TEXT NOT NULL DEFAULT 'member',
    post TEXT NOT NULL DEFAULT '',
    joined_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
"""

_CREATE_ARCH_KURGAN = """
CREATE TABLE IF NOT EXISTS arch_kurgan_state (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    state TEXT NOT NULL
);
"""

_CREATE_DIPLOMACY = """
CREATE TABLE IF NOT EXISTS clan_diplomacy (
    clan_a INTEGER NOT NULL,
    clan_b INTEGER NOT NULL,
    kind TEXT NOT NULL,
    requested_by INTEGER NOT NULL DEFAULT 0,
    created_at INTEGER NOT NULL,
    PRIMARY KEY (clan_a, clan_b)
);
"""

_CREATE_AI_CITIES = """
CREATE TABLE IF NOT EXISTS ai_cities ( 
    id INTEGER PRIMARY KEY AUTOINCREMENT, 
    name TEXT NOT NULL, 
    nation TEXT NOT NULL, 
    map_x INTEGER NOT NULL, 
    map_y INTEGER NOT NULL, 
    level INTEGER NOT NULL DEFAULT 1, 
    gold INTEGER NOT NULL DEFAULT 200, 
    wood INTEGER NOT NULL DEFAULT 200, 
    grain INTEGER NOT NULL DEFAULT 200, 
    stone INTEGER NOT NULL DEFAULT 200, 
    iron INTEGER NOT NULL DEFAULT 200, 
    built_code TEXT, 
    built_ready_at INTEGER NOT NULL DEFAULT 0, 
    income_at INTEGER NOT NULL DEFAULT 0, 
    UNIQUE(map_x, map_y) 
);
"""

_CREATE_BUFFS = """
CREATE TABLE IF NOT EXISTS buffs (
    vk_id INTEGER NOT NULL,
    code TEXT NOT NULL,
    until INTEGER NOT NULL,
    PRIMARY KEY (vk_id, code)
);
"""

_CREATE_ACHIEVEMENTS = """
CREATE TABLE IF NOT EXISTS achievements (
    vk_id INTEGER NOT NULL,
    code TEXT NOT NULL,
    earned_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (vk_id, code)
);
"""

_CREATE_BANNERS = """
CREATE TABLE IF NOT EXISTS banners (
    vk_id INTEGER NOT NULL,
    code TEXT NOT NULL,
    earned_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (vk_id, code)
);
"""

_CREATE_GARRISONS = """
CREATE TABLE IF NOT EXISTS garrisons (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    owner_vk_id INTEGER NOT NULL,
    x INTEGER NOT NULL,
    y INTEGER NOT NULL,
    army_json TEXT NOT NULL
);
"""

_CREATE_SPIES = """
CREATE TABLE IF NOT EXISTS spies (
    vk_id INTEGER PRIMARY KEY,
    x INTEGER NOT NULL,
    y INTEGER NOT NULL,
    ready_at INTEGER NOT NULL
);
"""

_CREATE_RALLIES = """
CREATE TABLE IF NOT EXISTS rallies (
    clan_id INTEGER PRIMARY KEY,
    x INTEGER NOT NULL,
    y INTEGER NOT NULL,
    initiator_vk_id INTEGER NOT NULL,
    arrive_at INTEGER NOT NULL,
    contributions_json TEXT NOT NULL DEFAULT '[]'
);
"""

_CREATE_ARCH_RALLIES = """
CREATE TABLE IF NOT EXISTS arch_rallies (
    clan_id INTEGER PRIMARY KEY,
    initiator_vk_id INTEGER NOT NULL,
    arrive_at INTEGER NOT NULL,
    contributions_json TEXT NOT NULL DEFAULT '[]'
);
"""

_CREATE_HEROES = """
CREATE TABLE IF NOT EXISTS heroes (
    vk_id INTEGER NOT NULL,
    code TEXT NOT NULL,
    state TEXT NOT NULL DEFAULT 'home',
    busy_ref TEXT,
    wounded_until INTEGER,
    dead INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (vk_id, code)
);
"""

_CREATE_CLAN_PENDING = """
CREATE TABLE IF NOT EXISTS clan_pending (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    clan_id INTEGER NOT NULL,
    vk_id INTEGER NOT NULL,
    kind TEXT NOT NULL,
    created_at INTEGER NOT NULL,
    UNIQUE(clan_id, vk_id, kind)
);
"""

_CREATE_EVENT_LOG = """
CREATE TABLE IF NOT EXISTS event_log (
    vk_id INTEGER PRIMARY KEY,
    next_at INTEGER NOT NULL DEFAULT 0
);
"""

_CREATE_CARAVAN_RAIDS = """
CREATE TABLE IF NOT EXISTS caravan_raids (
    vk_id INTEGER PRIMARY KEY,
    expires_at INTEGER NOT NULL,
    loot_json TEXT NOT NULL,
    guards INTEGER NOT NULL
);
"""

_CREATE_TREASURY_LOG = """
CREATE TABLE IF NOT EXISTS clan_treasury_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    clan_id INTEGER NOT NULL,
    ts INTEGER NOT NULL,
    kind TEXT NOT NULL,
    vk_id INTEGER,
    target_vk_id INTEGER,
    resource TEXT,
    amount INTEGER,
    note TEXT
);
"""

# Замок братчины: Застава → Острог → Рубленый город → Детинец → Кремль.
# Одна крепость на братчину (clan_id — ключ), Скрижаль — общий счёт очков науки.
#
# У стройки два счёта, и это два разных дела врозь: tech_code/tech_ready_at —
# **исследование** (очки Скрижали, даёт право строить), build_code/build_ready_at
# — **постройка** (ресурсы казны, ставит само дело). Они идут следом, а не
# разом: сначала братчина открывает «Острог», потом собирает лес и камень.
_CREATE_CLAN_KEEPS = """
CREATE TABLE IF NOT EXISTS clan_keeps (
    clan_id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    x INTEGER NOT NULL,
    y INTEGER NOT NULL,
    level INTEGER NOT NULL DEFAULT 1,
    science_points REAL NOT NULL DEFAULT 0,
    tech_code TEXT,
    tech_ready_at INTEGER NOT NULL DEFAULT 0,
    build_code TEXT,
    build_ready_at INTEGER NOT NULL DEFAULT 0,
    build_level INTEGER NOT NULL DEFAULT 0,
    founded_at INTEGER NOT NULL
);
"""

# Общий поход братчины: рати сходятся в крепости, а по сроку дружина выходит
# оттуда на названную цель (см. game/campaign.py). Пока идёт сбор, рати лежат в
# contributions_json — они не в гарнизоне и не в чужих руках.
_CREATE_CLAN_CAMPAIGNS = """
CREATE TABLE IF NOT EXISTS clan_campaigns (
    clan_id INTEGER PRIMARY KEY,
    target_x INTEGER NOT NULL,
    target_y INTEGER NOT NULL,
    initiator_vk_id INTEGER NOT NULL,
    arrive_at INTEGER NOT NULL,
    contributions_json TEXT NOT NULL DEFAULT '[]'
);
"""

# Кто сколько очков положил в Скрижаль братчины: по этой строке на участника.
_CREATE_CLAN_KEEP_CONTRIB = """
CREATE TABLE IF NOT EXISTS clan_keep_contrib (
    clan_id INTEGER NOT NULL,
    vk_id INTEGER NOT NULL,
    amount REAL NOT NULL DEFAULT 0,
    PRIMARY KEY (clan_id, vk_id)
);
"""

# Что братчина **изучила** в Скрижали: право строить (Острог, Книжную палату…).
# Изученное ещё не стоит на земле — за ним идёт стройка за ресурсы казны.
_CREATE_CLAN_KEEP_TECHS = """
CREATE TABLE IF NOT EXISTS clan_keep_techs (
    clan_id INTEGER NOT NULL,
    code TEXT NOT NULL,
    learned_at INTEGER NOT NULL,
    PRIMARY KEY (clan_id, code)
);
"""

# Что братчина **отстроила**: уровень здания и дата. Только отсюда идут бонусы:
# ступень крепости поднимает не это, а level в clan_keeps после стройки.
_CREATE_CLAN_KEEP_BUILT = """
CREATE TABLE IF NOT EXISTS clan_keep_built (
    clan_id INTEGER NOT NULL,
    code TEXT NOT NULL,
    level INTEGER NOT NULL DEFAULT 1,
    built_at INTEGER NOT NULL,
    PRIMARY KEY (clan_id, code)
);
"""

# Журнал движений ресурсов игрока: каждая находка и каждая трата. Нужен, чтобы
# на вопрос «куда ушло добро» был след, а не догадка: без него потерю вроде
# обрезки амбаров приходилось считать арифметикой событий.
_CREATE_RES_LOG = """
CREATE TABLE IF NOT EXISTS res_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    vk_id INTEGER NOT NULL,
    ts INTEGER NOT NULL,
    kind TEXT NOT NULL,
    resource TEXT NOT NULL,
    amount INTEGER NOT NULL,
    note TEXT,
    refunded INTEGER NOT NULL DEFAULT 0
);
"""

_CREATE_PATROLS = """
CREATE TABLE IF NOT EXISTS patrols (
    vk_id INTEGER PRIMARY KEY,
    x INTEGER NOT NULL,
    y INTEGER NOT NULL,
    ready_at INTEGER NOT NULL
);
"""

_CREATE_NOTIFICATIONS = """
CREATE TABLE IF NOT EXISTS notifications (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    vk_id INTEGER NOT NULL,
    text TEXT NOT NULL,
    created_at INTEGER NOT NULL,
    is_read INTEGER NOT NULL DEFAULT 0,
    digest TEXT NOT NULL DEFAULT '',
    digest_json TEXT NOT NULL DEFAULT ''
);
"""

# Игроки, которым VK отказал в отправке («нельзя писать без разрешения»).
# Строка живёт, пока срок не истёк: игрок может открыть сообщения обратно.
_CREATE_NOTIFY_MUTES = """
CREATE TABLE IF NOT EXISTS notify_mutes (
    vk_id INTEGER PRIMARY KEY,
    until INTEGER NOT NULL,
    note TEXT DEFAULT ''
);
"""

_CREATE_BATTLE_HISTORY = """
CREATE TABLE IF NOT EXISTS battle_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    vk_id INTEGER NOT NULL,
    kind TEXT NOT NULL,
    icon TEXT NOT NULL DEFAULT '⚔',
    title TEXT NOT NULL,
    result TEXT NOT NULL DEFAULT '',
    full_text TEXT NOT NULL DEFAULT '',
    created_at INTEGER NOT NULL
);
"""

_CREATE_TOP_SNAPSHOT = """
CREATE TABLE IF NOT EXISTS top_snapshot (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    updated_at INTEGER NOT NULL,
    data TEXT NOT NULL
);
"""

_CREATE_MARKET_ORDERS = """
CREATE TABLE IF NOT EXISTS market_orders (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    seller_vk_id INTEGER NOT NULL,
    resource TEXT NOT NULL,
    amount INTEGER NOT NULL CHECK(amount > 0),
    remaining INTEGER NOT NULL CHECK(remaining >= 0),
    price INTEGER NOT NULL CHECK(price > 0),
    created_at INTEGER NOT NULL
);
"""

_CREATE_RAID_LOG = """
CREATE TABLE IF NOT EXISTS raid_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    vk_id INTEGER NOT NULL,
    target_vk_id INTEGER NOT NULL,
    x INTEGER NOT NULL,
    y INTEGER NOT NULL,
    ts INTEGER NOT NULL,
    kind TEXT NOT NULL DEFAULT 'rob'
);
"""

# Память дозора: что один игрок видел птицами на клетке. Одна запись на
# смотрящего и клетку — новый доклад затирает старый, и таблица не пухнет.
# `owner_line` хранится готовым именем: это доклад, а не справка о живом
# игроке, и имя в нём такое, каким его принесли птицы.
_CREATE_INTEL_NOTES = """
CREATE TABLE IF NOT EXISTS intel_notes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    vk_id INTEGER NOT NULL,
    x INTEGER NOT NULL,
    y INTEGER NOT NULL,
    owner_vk INTEGER NOT NULL DEFAULT 0,
    owner_line TEXT NOT NULL DEFAULT '',
    seen_at INTEGER NOT NULL DEFAULT 0
);
"""

_CREATE_DISCOVERIES = """
CREATE TABLE IF NOT EXISTS discoveries (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    vk_id INTEGER NOT NULL,
    x INTEGER NOT NULL,
    y INTEGER NOT NULL,
    tier INTEGER NOT NULL,
    found_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

"""

# Разведанные локации 10×10: тракты, по которым игрок видит чужие
# караваны и войска («Походы» на карте). Пополняются патрулём и птицами.
_CREATE_SCOUTED = """
CREATE TABLE IF NOT EXISTS scouted_locations (
    vk_id INTEGER NOT NULL,
    lx INTEGER NOT NULL,
    ly INTEGER NOT NULL,
    discovered_at INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (vk_id, lx, ly)
);
"""


async def init_db() -> None:
    async with aiosqlite.connect(_path()) as db:
        await db.execute("PRAGMA journal_mode=WAL")
        # WAL + synchronous=NORMAL: быстрые записи фоновых задач при сохранной
        # целостности (журнал в WAL переживает падение без потери транзакций).
        await db.execute("PRAGMA synchronous=NORMAL")
        await db.execute("PRAGMA busy_timeout=5000")
        await db.execute("PRAGMA foreign_keys=ON")
        await db.execute(_CREATE_PLAYERS)
        await db.execute(_CREATE_BUILDINGS)
        await db.execute(_CREATE_ARMIES)
        await db.execute(_CREATE_TRAININGS)
        await db.execute(_CREATE_SCIENCES)
        await db.execute(_CREATE_RESEARCHES)
        await db.execute(_CREATE_EXPEDITIONS)
        await db.execute(_CREATE_ARTEFACTS)
        await db.execute(_CREATE_ESTATES)
        await db.execute(_CREATE_RAIDS)
        await db.execute(_CREATE_SCOUTS)
        await db.execute(_CREATE_MARCHES)
        await db.execute(_CREATE_TRANSFERS)
        await db.execute(_CREATE_CLANS)
        await db.execute(_CREATE_AI_CITIES)
        await db.execute(_CREATE_ARCH_KURGAN)
        await db.execute(_CREATE_CLAN_MEMBERS)
        await db.execute(_CREATE_DIPLOMACY)
        await db.execute(_CREATE_BUFFS)
        await db.execute(_CREATE_ACHIEVEMENTS)
        await db.execute(_CREATE_BANNERS)
        await db.execute(_CREATE_GARRISONS)
        await db.execute(_CREATE_SPIES)
        await db.execute(_CREATE_RALLIES)
        await db.execute(_CREATE_ARCH_RALLIES)
        await db.execute(_CREATE_HEROES)
        await db.execute(_CREATE_CLAN_PENDING)
        await db.execute(_CREATE_EVENT_LOG)
        await db.execute(_CREATE_CARAVAN_RAIDS)
        await db.execute(_CREATE_TREASURY_LOG)
        await db.execute(_CREATE_CLAN_KEEPS)
        await db.execute(_CREATE_CLAN_CAMPAIGNS)
        await db.execute(_CREATE_CLAN_KEEP_CONTRIB)
        await db.execute(_CREATE_CLAN_KEEP_TECHS)
        await db.execute(_CREATE_CLAN_KEEP_BUILT)
        await db.execute(_CREATE_PATROLS)
        await db.execute(_CREATE_RES_LOG)
        await db.execute(
            "CREATE INDEX IF NOT EXISTS res_log_vk ON res_log (vk_id, id)")
        await db.execute(_CREATE_DISCOVERIES)
        await db.execute(_CREATE_SCOUTED)
        await db.execute(_CREATE_INTEL_NOTES)
        # Одна запись на смотрящего и клетку: новый доклад затирает старый.
        await db.execute("CREATE UNIQUE INDEX IF NOT EXISTS intel_notes_cell"
                         " ON intel_notes (vk_id, x, y)")
        await db.execute(_CREATE_MARKET_ORDERS)
        await db.execute(_CREATE_RAID_LOG)
        cur = await db.execute("PRAGMA table_info(raid_log)")
        raid_cols = {row[1] for row in await cur.fetchall()}
        if raid_cols and "kind" not in raid_cols:
            # Старые записи писались без вида удара. Все они — грабежи и
            # полон; считать их грабежами безопаснее, чем обнулить лимит
            # на сутки после обновления.
            await db.execute(
                "ALTER TABLE raid_log ADD COLUMN kind TEXT NOT NULL DEFAULT 'rob'"
            )
        await db.execute(_CREATE_CAMPS)
        await db.execute(_CREATE_SITES)
        await db.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS sites_cell ON sites (x, y)")
        await db.execute(_CREATE_NOTIFICATIONS)
        cur = await db.execute("PRAGMA table_info(notifications)")
        note_cols = {row[1] for row in await cur.fetchall()}
        if note_cols and "digest" not in note_cols:
            # Свёрнутые вести дня (`game/digest`): у строки появляется вид
            # свёртки, чтобы новый случай обновлял её, а не плодил рядом.
            await db.execute(
                "ALTER TABLE notifications ADD COLUMN digest TEXT NOT NULL DEFAULT ''"
            )
        if note_cols and "digest_json" not in note_cols:
            await db.execute(
                "ALTER TABLE notifications ADD COLUMN digest_json TEXT NOT NULL DEFAULT ''"
            )
        await db.execute(_CREATE_NOTIFY_MUTES)
        await db.execute(_CREATE_BATTLE_HISTORY)
        await db.execute(_CREATE_TOP_SNAPSHOT)
        await _migrate_sieges_away(db)
        await _freeze_owned_silver_estates(db)
        await _cleanup_estate_location_overflow(db)
        await _thin_wild_estates(db)
        await _migrate_trainings(db)
        await _migrate_res_log(db)
        cur = await db.execute("PRAGMA table_info(players)")
        cols = {row[1] for row in await cur.fetchall()}
        if "last_tick" not in cols:
            await db.execute("ALTER TABLE players ADD COLUMN last_tick INTEGER")
        if "res_frac" not in cols:
            await db.execute("ALTER TABLE players ADD COLUMN res_frac TEXT DEFAULT '{}'")
        if "loyalty" not in cols:
            # Верность рати (`game/loyalty.py`): мера недоплаты жалования.
            # Старым городам она сразу полная — рать служила, покуда платили.
            await db.execute(
                "ALTER TABLE players ADD COLUMN loyalty REAL NOT NULL DEFAULT 100"
            )
        if "city_name" not in cols:
            await db.execute("ALTER TABLE players ADD COLUMN city_name TEXT")
        if "menu" not in cols:
            await db.execute("ALTER TABLE players ADD COLUMN menu TEXT DEFAULT 'main'")
        if "map_x" not in cols:
            await db.execute("ALTER TABLE players ADD COLUMN map_x INTEGER")
        if "map_y" not in cols:
            await db.execute("ALTER TABLE players ADD COLUMN map_y INTEGER")
        if "quest_step" not in cols:
            await db.execute(
                "ALTER TABLE players ADD COLUMN quest_step INTEGER NOT NULL DEFAULT 0"
            )
        if "expeditions_done" not in cols:
            await db.execute(
                "ALTER TABLE players ADD COLUMN expeditions_done INTEGER NOT NULL DEFAULT 0"
            )
        if "scouts_done" not in cols:
            await db.execute(
                "ALTER TABLE players ADD COLUMN scouts_done INTEGER NOT NULL DEFAULT 0"
            )
        if "wins" not in cols:
            await db.execute("ALTER TABLE players ADD COLUMN wins INTEGER NOT NULL DEFAULT 0")
        if "win_battles_json" not in cols:
            await db.execute(
                "ALTER TABLE players ADD COLUMN win_battles_json TEXT NOT NULL DEFAULT '{}'"
            )
        # Счётчики подвигов, которые не сводятся к победам (Торвальд — удары
        # наёмников в бою независимо от исхода): {"mercenary_strike": 7}.
        if "hero_deeds_json" not in cols:
            await db.execute(
                "ALTER TABLE players ADD COLUMN hero_deeds_json TEXT NOT NULL DEFAULT '{}'"
            )
        if "last_daily" not in cols:
            await db.execute("ALTER TABLE players ADD COLUMN last_daily TEXT")
        if "daily_streak" not in cols:
            await db.execute(
                "ALTER TABLE players ADD COLUMN daily_streak INTEGER NOT NULL DEFAULT 0"
            )
        cur = await db.execute("PRAGMA table_info(marches)")
        mcols = {row[1] for row in await cur.fetchall()}
        if mcols and "kind" not in mcols:
            await db.execute(
                "ALTER TABLE marches ADD COLUMN kind TEXT NOT NULL DEFAULT 'attack'"
            )
        # alerted: рать уже попала в чужой дозор и о ней предупредили город.
        cur = await db.execute("PRAGMA table_info(marches)")
        mcols = {row[1] for row in await cur.fetchall()}
        if mcols and "alerted" not in mcols:
            await db.execute(
                "ALTER TABLE marches ADD COLUMN alerted INTEGER NOT NULL DEFAULT 0"
            )
        # Старые установки имели marches с vk_id PRIMARY KEY (один поход на игрока).
        # Пересоздаём таблицу с автоинкрементным id, сохраняя активные походы.
        if mcols and "id" not in mcols:
            await db.execute("ALTER TABLE marches RENAME TO marches_legacy")
            await db.execute(_CREATE_MARCHES)
            await db.execute(
                "INSERT INTO marches (vk_id, x, y, army_json, ready_at, kind) "
                "SELECT vk_id, x, y, army_json, ready_at, kind FROM marches_legacy"
            )
            await db.execute("DROP TABLE marches_legacy")
        if "science_points" not in cols:
            await db.execute(
                "ALTER TABLE players ADD COLUMN science_points REAL NOT NULL DEFAULT 0"
            )
        cur = await db.execute("PRAGMA table_info(raids)")
        rcols = {row[1] for row in await cur.fetchall()}
        if rcols and "x" not in rcols:
            await db.execute("ALTER TABLE raids ADD COLUMN x INTEGER NOT NULL DEFAULT 0")
            await db.execute("ALTER TABLE raids ADD COLUMN y INTEGER NOT NULL DEFAULT 0")
        cur = await db.execute("PRAGMA table_info(expeditions)")
        ecols = {row[1] for row in await cur.fetchall()}
        if ecols and "x" not in ecols:
            await db.execute("ALTER TABLE expeditions ADD COLUMN x INTEGER")
            await db.execute("ALTER TABLE expeditions ADD COLUMN y INTEGER")
        # Старые установки имели expeditions с vk_id PRIMARY KEY.
        # Пересоздаём только эту техническую таблицу, сохраняя активные походы.
        if ecols and "id" not in ecols:
            await db.execute("ALTER TABLE expeditions RENAME TO expeditions_legacy")
            await db.execute(_CREATE_EXPEDITIONS)
            await db.execute(
                "INSERT INTO expeditions (vk_id, tier, ready_at, army_json, x, y) "
                "SELECT vk_id, tier, ready_at, army_json, x, y FROM expeditions_legacy"
            )
            await db.execute("DROP TABLE expeditions_legacy")
        if ecols and "army_json" not in ecols:
            await db.execute("ALTER TABLE expeditions ADD COLUMN army_json TEXT NOT NULL DEFAULT '{}'")
        # Дозор считает, где отряд сейчас: без времени выхода путь не построить.
        if ecols and "created_at" not in ecols:
            await db.execute("ALTER TABLE expeditions ADD COLUMN created_at INTEGER NOT NULL DEFAULT 0")
        cur = await db.execute("PRAGMA table_info(battle_history)")
        hcols = {row[1] for row in await cur.fetchall()}
        if hcols and "full_text" not in hcols:
            await db.execute(
                "ALTER TABLE battle_history ADD COLUMN full_text TEXT NOT NULL DEFAULT ''"
            )
        cur = await db.execute("PRAGMA table_info(transfers)")
        trcols = {row[1] for row in await cur.fetchall()}
        if trcols and "created_at" not in trcols:
            await db.execute("ALTER TABLE transfers ADD COLUMN created_at INTEGER NOT NULL DEFAULT 0")
        if trcols and "kind" not in trcols:
            await db.execute("ALTER TABLE transfers ADD COLUMN kind TEXT NOT NULL DEFAULT 'transfer'")
        if trcols and "army_json" not in trcols:
            await db.execute("ALTER TABLE transfers ADD COLUMN army_json TEXT NOT NULL DEFAULT '{}'")
        cur = await db.execute("PRAGMA table_info(marches)")
        mcols = {row[1] for row in await cur.fetchall()}
        if mcols and "created_at" not in mcols:
            await db.execute("ALTER TABLE marches ADD COLUMN created_at INTEGER NOT NULL DEFAULT 0")
            # Старым маршам (перехватам и атакам) проставим примерное время старта,
            # чтобы суточный лимит перехватов считался честно.
            await db.execute("UPDATE marches SET created_at = ready_at - 1800 WHERE created_at = 0")
        if mcols and "target_kind" not in mcols:
            await db.execute("ALTER TABLE marches ADD COLUMN target_kind TEXT NOT NULL DEFAULT ''")
            await db.execute("ALTER TABLE marches ADD COLUMN target_id INTEGER NOT NULL DEFAULT 0")
        if mcols and "plan" not in mcols:
            # Замысел боя: выбор игрока до сечи должен доехать до самой сечи.
            await db.execute(
                "ALTER TABLE marches ADD COLUMN plan TEXT NOT NULL DEFAULT ''")
        if mcols and "loot_json" not in mcols:
            # Добыча едет вместе с обозом и сдаётся на склад по возвращении рати.
            await db.execute("ALTER TABLE marches ADD COLUMN loot_json TEXT NOT NULL DEFAULT '{}'")
        if mcols and "held_until" not in mcols:
            # Заявка на строку: до этого срока рать занята чужим боем.
            await db.execute(
                "ALTER TABLE marches ADD COLUMN held_until INTEGER NOT NULL DEFAULT 0")
        if trcols and "held_until" not in trcols:
            await db.execute(
                "ALTER TABLE transfers ADD COLUMN held_until INTEGER NOT NULL DEFAULT 0")
        cur = await db.execute("PRAGMA table_info(clan_keeps)")
        kcols = {row[1] for row in await cur.fetchall()}
        if kcols and "build_code" not in kcols:
            await db.execute("ALTER TABLE clan_keeps ADD COLUMN build_code TEXT")
        if kcols and "build_ready_at" not in kcols:
            await db.execute(
                "ALTER TABLE clan_keeps ADD COLUMN build_ready_at INTEGER NOT NULL DEFAULT 0")
        if kcols and "build_level" not in kcols:
            await db.execute(
                "ALTER TABLE clan_keeps ADD COLUMN build_level INTEGER NOT NULL DEFAULT 0")
        if kcols and "income_at" not in kcols:
            await db.execute(
                "ALTER TABLE clan_keeps ADD COLUMN income_at INTEGER NOT NULL DEFAULT 0")
        cur = await db.execute("PRAGMA table_info(clan_keep_built)")
        bcols = {row[1] for row in await cur.fetchall()}
        if bcols and "level" not in bcols:
            await db.execute(
                "ALTER TABLE clan_keep_built ADD COLUMN level INTEGER NOT NULL DEFAULT 1")
        cur = await db.execute("PRAGMA table_info(clans)")
        ccols = {row[1] for row in await cur.fetchall()}
        cur = await db.execute("PRAGMA table_info(clan_members)")
        cmcols = {row[1] for row in await cur.fetchall()}
        if cmcols and "role" not in cmcols:
            await db.execute(
                "ALTER TABLE clan_members ADD COLUMN role TEXT NOT NULL DEFAULT 'member'"
            )
        # Чин — должность в братчине (воевода, казначей, разведчик, дипломат):
        # отдельно от уровня (глава, старшина, дружинник), потому что один
        # человек может быть и старшиной, и воеводой (см. game/clan_rights.py).
        if cmcols and "post" not in cmcols:
            await db.execute(
                "ALTER TABLE clan_members ADD COLUMN post TEXT NOT NULL DEFAULT ''"
            )
        if "population_debt" not in cols:
            await db.execute(
                "ALTER TABLE players ADD COLUMN population_debt INTEGER NOT NULL DEFAULT 0"
            )
        if "market_trades" not in cols:
            await db.execute(
                "ALTER TABLE players ADD COLUMN market_trades INTEGER NOT NULL DEFAULT 0"
            )
        if "silver_earned" not in cols:
            await db.execute(
                "ALTER TABLE players ADD COLUMN silver_earned INTEGER NOT NULL DEFAULT 0"
            )
            # Истории добычи серебра нигде не хранилось: нынешним игрокам
            # засеваем счётчик остатком в казне. Дальше он только растёт, и
            # трата на свиток или выкуп витязя славы больше не срезает.
            await db.execute("UPDATE players SET silver_earned = silver WHERE silver > 0")
        # Строения, добавленные после регистрации игрока (например, Золотой
        # прииск), раньше не имели строк в buildings — UPDATE постройки молча
        # ничего не делал. Гарантируем строку на каждое здание каждого игрока.
        for b in BUILDINGS:
            await db.execute(
                "INSERT OR IGNORE INTO buildings (vk_id, code, level) "
                "SELECT vk_id, ?, 0 FROM players",
                (b.code,),
            )
        # Битые ряды зданий (коды, убранные/переименованные в игре) чистим:
        # они роняли тик игрока (KeyError в tick.collect) и замораживали
        # фоновые задачи — войско выглядело вечно «в походе».
        await db.execute(
            "DELETE FROM buildings WHERE code NOT IN ({})".format(
                ",".join("?" * len(BUILDINGS))),
            [b.code for b in BUILDINGS],
        )
        cur = await db.execute("PRAGMA table_info(estates)")
        ecols = {row[1] for row in await cur.fetchall()}
        for name, definition in (("x", "INTEGER"), ("y", "INTEGER"), ("expires_at", "INTEGER"), ("garrison_json", "TEXT NOT NULL DEFAULT '{}'")):
            if name not in ecols:
                await db.execute(f"ALTER TABLE estates ADD COLUMN {name} {definition}")
        if ccols and "detinets_level" not in ccols:
            await db.execute(
                "ALTER TABLE clans ADD COLUMN detinets_level INTEGER NOT NULL DEFAULT 0"
            )
        # Автозащита от битых членств: ряды в clan_members, ссылающиеся на уже
        # удалённый клан, иначе роняли создание/вступление в братчину (UNIQUE).
        await db.execute(
            "DELETE FROM clan_members"
            " WHERE NOT EXISTS (SELECT 1 FROM clans c WHERE c.id = clan_members.clan_id)"
        )
        # Самопроверка целостности: осиротевшие марши, караваны, владения,
        # гарнизоны и прочие ряды, ссылающиеся на несуществующих игроков.
        await integrity_audit(db)
        # Индексы для горячих запросов: рендер карты, летопись, рынок.
        await db.execute("CREATE INDEX IF NOT EXISTS idx_players_coords ON players(map_x, map_y)")
        await db.execute("CREATE INDEX IF NOT EXISTS idx_estates_coords ON estates(x, y)")
        await db.execute("CREATE INDEX IF NOT EXISTS idx_battle_history_vk ON battle_history(vk_id, id)")
        await db.execute("CREATE INDEX IF NOT EXISTS idx_market_active ON market_orders(remaining)")
        await db.execute("CREATE INDEX IF NOT EXISTS idx_notifications_vk ON notifications(vk_id, id)")
        await db.execute("CREATE INDEX IF NOT EXISTS idx_trainings_vk ON trainings(vk_id, ready_at)")
        await db.execute("CREATE INDEX IF NOT EXISTS idx_marches_vk ON marches(vk_id, id)")
        await db.execute("CREATE INDEX IF NOT EXISTS idx_expeditions_vk ON expeditions(vk_id)")
        await db.execute("CREATE INDEX IF NOT EXISTS idx_transfers_vk ON transfers(vk_from, id)")
        await db.execute("CREATE INDEX IF NOT EXISTS idx_garrisons_owner ON garrisons(owner_vk_id)")
        await db.execute("CREATE INDEX IF NOT EXISTS idx_clan_members_vk ON clan_members(vk_id)")
        await db.execute("CREATE INDEX IF NOT EXISTS idx_res_log_ts ON res_log(ts)")
        await db.execute("CREATE INDEX IF NOT EXISTS idx_notifications_created ON notifications(created_at)")
        await db.execute("CREATE INDEX IF NOT EXISTS idx_battle_history_created ON battle_history(created_at)")
        await db.commit()


async def _migrate_sieges_away(db) -> None:
    """Осад в игре больше нет: рати под стенами возвращаются домой, таблица — вон.

    Осаждённая рать лежала не в городе и не в походе — только в строке осады.
    Убрать таблицу, не вернув войско, значило бы стереть игроку армию: потому
    рать сначала возвращается в город (идемпотентно — второй проход найдёт
    пустую таблицу), и только потом строка удаляется.
    """
    cur = await db.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND name = 'sieges'"
    )
    if not await cur.fetchone():
        return
    cur = await db.execute("SELECT attacker_vk_id, army_json FROM sieges")
    for attacker_vk_id, army_json in await cur.fetchall():
        army = json.loads(army_json or "{}")
        for slot, count in (army or {}).items():
            if count:
                await db.execute(
                    "INSERT INTO armies (vk_id, slot, count) VALUES (?, ?, ?) "
                    "ON CONFLICT(vk_id, slot) DO UPDATE SET count = count + excluded.count",
                    (attacker_vk_id, slot, count),
                )
    await db.execute("DROP TABLE IF EXISTS sieges")
    await db.commit()


async def _migrate_res_log(db) -> None:
    """Журнал ресурсов завёлся без отметки о возврате; дописываем её на месте."""
    cur = await db.execute("PRAGMA table_info(res_log)")
    cols = {row[1] for row in await cur.fetchall()}
    if cols and "refunded" not in cols:
        await db.execute(
            "ALTER TABLE res_log ADD COLUMN refunded INTEGER NOT NULL DEFAULT 0")


async def _migrate_trainings(db) -> None:
    """Раньше у игрока была одна очередь найма (vk_id PRIMARY KEY).
    Пересобираем таблицу, чтобы хранить несколько одновременных наймов."""
    cur = await db.execute("PRAGMA table_info(trainings)")
    cols = await cur.fetchall()
    if not cols:
        return
    has_pk = any(bool(row[5]) for row in cols)
    if has_pk:
        await db.execute(
            "CREATE TABLE IF NOT EXISTS trainings_old AS "
            "SELECT vk_id, slot, count, ready_at FROM trainings")
        await db.execute("DROP TABLE trainings")
        await db.execute(_CREATE_TRAININGS)
        await db.execute(
            "INSERT INTO trainings (vk_id, slot, count, ready_at) "
            "SELECT vk_id, slot, count, ready_at FROM trainings_old")
        await db.execute("DROP TABLE trainings_old")
        await db.commit()


async def _freeze_owned_silver_estates(db) -> int:
    """Соляной промысел у владельца бессрочен.

    Срок ставится только дикому промыслу. Захваченный переживает старый
    `expires_at` — иначе варница исчезала через день-два после боя, а игрок
    видел на её клетке уже другое владение.
    """
    cur = await db.execute(
        "UPDATE estates SET expires_at = NULL"
        " WHERE vk_id != 0 AND type IN ('varnitsa', 'solyanaya_varnitsa')"
    )
    await db.commit()
    return cur.rowcount


async def _cleanup_estate_location_overflow(db) -> int:
    """Оставляет до трёх активных владений в локации 10x10.

    Владения игроков не удаляются: сверх трёх снимаются только дикие, начиная
    с самых новых. Иначе чистка могла стереть захваченную варницу и открыть
    клетку случайному владению.
    """
    import json as _json
    import db as _dbmod  # параметр db затеняет модуль — тут нужно уведомление

    now = int(time.time())
    cur = await db.execute(
        "SELECT id, vk_id, x, y FROM estates "
        "WHERE x IS NOT NULL AND y IS NOT NULL "
        "AND (expires_at IS NULL OR expires_at > ?) "
        "ORDER BY id ASC",
        (now,),
    )
    rows = await cur.fetchall()
    from game.estates import overflow_estate_ids
    remove = overflow_estate_ids(rows)
    if remove:
        coords = []
        cur2 = await db.execute(
            "SELECT id, x, y FROM estates WHERE id IN ({})".format(",".join("?" * len(remove))),
            remove,
        )
        for row in await cur2.fetchall():
            coords.append((int(row[1]), int(row[2])))
        await db.executemany("DELETE FROM estates WHERE id = ?", [(estate_id,) for estate_id in remove])
        if coords:
            # Гарнизоны с удаляемых клеток не исчезают бесследно: войско
            # возвращается владельцам (раньше 300 конницы могли пропасть тут).
            cur3 = await db.execute(
                "SELECT owner_vk_id, army_json FROM garrisons WHERE "
                + " OR ".join("(x = ? AND y = ?)" for _ in coords),
                [c for xy in coords for c in xy],
            )
            refunds: dict[int, dict[str, int]] = {}
            for g in await cur3.fetchall():
                bucket = refunds.setdefault(int(g[0]), {})
                for slot, cnt in (_json.loads(g[1]) or {}).items():
                    if cnt:
                        bucket[slot] = bucket.get(slot, 0) + int(cnt)
            await db.executemany("DELETE FROM garrisons WHERE x = ? AND y = ?", coords)
            await db.commit()
            for vk_id, army in refunds.items():
                for slot, cnt in army.items():
                    await db.execute(
                        "INSERT INTO armies (vk_id, slot, count) VALUES (?, ?, ?) "
                        "ON CONFLICT(vk_id, slot) DO UPDATE SET count = count + excluded.count",
                        (vk_id, slot, cnt),
                    )
                await db.commit()
            await db.commit()
        await db.commit()
        import logging
        logging.getLogger(__name__).info("estate overflow cleanup removed %d records", len(remove))
        # Уведомления — после закрытия транзакции чистки, чтобы не держать блокировку.
        from game.units import ru_name
        for vk_id, army in refunds.items():
            await _dbmod.add_notification(
                vk_id,
                "🏞 Владение было утрачено. Гарнизон вернулся домой: "
                + ", ".join("{} ×{}".format(ru_name(s), n) for s, n in army.items()),
            )
    return len(remove)


async def cleanup_estate_location_overflow() -> int:
    async with aiosqlite.connect(_path()) as db:
        return await _cleanup_estate_location_overflow(db)


WILD_ESTATE_BUDGET = 100


async def _thin_wild_estates(db, cap: int = WILD_ESTATE_BUDGET) -> int:
    """Дикие (не захваченные) владения не должны зарастать по всей карте.

    Оставляем `cap` самых старых диких владений, свежие сверх квоты удаляем.
    Захваченные игроками владения не трогаем.
    """
    import json as _json
    import db as _dbmod  # параметр db затеняет модуль — тут нужно уведомление

    now = int(time.time())
    cur = await db.execute(
        "SELECT id FROM estates WHERE vk_id = 0 "
        "AND (expires_at IS NULL OR expires_at > ?) ORDER BY id ASC",
        (now,),
    )
    ids = [int(row[0]) for row in await cur.fetchall()]
    remove = ids[cap:]
    if remove:
        coords = []
        cur2 = await db.execute(
            "SELECT id, x, y FROM estates WHERE id IN ({})".format(",".join("?" * len(remove))),
            remove,
        )
        for row in await cur2.fetchall():
            coords.append((int(row[1]), int(row[2])))
        await db.executemany("DELETE FROM estates WHERE id = ?", [(i,) for i in remove])
        if coords:
            # Гарнизоны с удаляемых клеток возвращаются владельцам.
            cur3 = await db.execute(
                "SELECT owner_vk_id, army_json FROM garrisons WHERE "
                + " OR ".join("(x = ? AND y = ?)" for _ in coords),
                [c for xy in coords for c in xy],
            )
            refunds: dict[int, dict[str, int]] = {}
            for g in await cur3.fetchall():
                bucket = refunds.setdefault(int(g[0]), {})
                for slot, cnt in (_json.loads(g[1]) or {}).items():
                    if cnt:
                        bucket[slot] = bucket.get(slot, 0) + int(cnt)
            await db.executemany("DELETE FROM garrisons WHERE x = ? AND y = ?", coords)
            await db.commit()
            for vk_id, army in refunds.items():
                for slot, cnt in army.items():
                    await db.execute(
                        "INSERT INTO armies (vk_id, slot, count) VALUES (?, ?, ?) "
                        "ON CONFLICT(vk_id, slot) DO UPDATE SET count = count + excluded.count",
                        (vk_id, slot, cnt),
                    )
                await db.commit()
            await db.commit()
        await db.commit()
        import logging
        logging.getLogger(__name__).info("wild estates thinned: removed %d", len(remove))
        # Уведомления — после закрытия транзакции, чтобы не держать блокировку.
        from game.units import ru_name
        for vk_id, army in refunds.items():
            await _dbmod.add_notification(
                vk_id,
                "🏞 Владение было утрачено. Гарнизон вернулся домой: "
                + ", ".join("{} ×{}".format(ru_name(s), n) for s, n in army.items()),
            )
    return len(remove)


async def integrity_check(path: str | None = None) -> str:
    """PRAGMA integrity_check живой базы: "ok" или чем именно она больна.

    Своё короткое соединение, а не общий пул: проверка делает полный проход по
    страницам и в очередь тиков игроков ей лезть незачем. WAL читается вместе
    с файлом, поэтому свежие записи проверяются, а не игнорируются. Возвращает
    "ok" либо первые найденные беды строкой (список целиком бывает длинным).
    """
    import sqlite3

    target = path or _path()
    conn = sqlite3.connect(target, timeout=30)
    try:
        try:
            rows = conn.execute("PRAGMA integrity_check").fetchall()
        except sqlite3.DatabaseError as exc:
            # Порча бывает такой, что страницы не читаются вовсе: это тот же
            # ответ «не ok», только сказанный исключением.
            return "сбой чтения: {}".format(exc)
    finally:
        conn.close()
    lines = [str(row[0]) for row in rows if row and row[0]]
    if len(lines) == 1 and lines[0].lower() == "ok":
        return "ok"
    head = "; ".join(lines[:5])
    if len(lines) > 5:
        head += "; ещё {}".format(len(lines) - 5)
    return head or "integrity_check не ответил"


async def backup_to(path: str) -> None:
    import sqlite3

    src = sqlite3.connect(_path())
    # Склеить WAL в основной файл перед копией: иначе бэкап может уехать без свежих страниц.
    src.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    dst = sqlite3.connect(path)
    with dst:
        src.backup(dst)
    src.close()
    dst.close()
    # Свежий бэкап проверяем тем же вопросом, что и живую базу: пустая копия
    # без integrity_check — не бэкап, а надежда.
    check = sqlite3.connect(path)
    try:
        result = check.execute("PRAGMA integrity_check").fetchone()
        if not result or result[0] != "ok":
            raise RuntimeError(f"backup integrity_check failed: {result}")
    finally:
        check.close()


# Таблицы со ссылкой на игрока: (таблица, колонка-владелец, минимальный vk_id).
# Для estates минимум 1: дикие владения (vk_id=0) легитимны и не трогаются.
_ORPHAN_TABLES = (
    ("marches", "vk_id", 1),
    ("transfers", "vk_from", 1),
    ("estates", "vk_id", 1),
    ("garrisons", "owner_vk_id", 1),
    ("raids", "vk_id", 1),
    ("scouts", "vk_id", 1),
    ("spies", "vk_id", 1),
    ("patrols", "vk_id", 1),
    ("expeditions", "vk_id", 1),
    ("market_orders", "seller_vk_id", 1),
    ("notifications", "vk_id", 1),
    ("battle_history", "vk_id", 1),
    ("trainings", "vk_id", 1),
    ("researches", "vk_id", 1),
    ("artefacts", "vk_id", 1),
    ("buffs", "vk_id", 1),
    ("achievements", "vk_id", 1),
    ("discoveries", "vk_id", 1),
    ("intel_notes", "vk_id", 1),
)


async def integrity_audit(db) -> int:
    """Самопроверка целостности при старте: удаляет ряды, ссылающиеся на
    несуществующих игроков (осиротевшие марши, караваны, владения, гарнизоны,
    экспедиции и т.д.). Принимает открытое соединение (для init_db).
    Возвращает число удалённых рядов. Дикие владения (vk_id=0) не трогает."""
    removed = 0
    for table, col, min_vk in _ORPHAN_TABLES:
        try:
            cur = await db.execute(
                f"DELETE FROM {table} WHERE {col} >= ?"
                " AND NOT EXISTS (SELECT 1 FROM players p WHERE p.vk_id ="
                f" {table}.{col})",
                (min_vk,),
            )
            removed += cur.rowcount or 0
        except Exception:
            continue  # таблицы может не быть в очень старой базе — не роняем старт
    # Юниты, удалённые из игры (например, «Уникальное войско»): чистим их следы,
    # чтобы старые данные не ломали тики и рендеринг армии.
    try:
        from game.units import UNIT_BY_CODE
        slots = tuple(UNIT_BY_CODE)
        placeholders = ",".join("?" * len(slots))
        for table in ("armies", "trainings"):
            cur = await db.execute(
                f"DELETE FROM {table} WHERE slot NOT IN ({placeholders})", slots
            )
            removed += cur.rowcount or 0
        for table, col in (("marches", "army_json"), ("garrisons", "army_json")):
            cur = await db.execute(f"SELECT id, {col} FROM {table}")
            for row_id, js in await cur.fetchall():
                if not js or "unique" not in js:
                    continue
                try:
                    data = json.loads(js)
                except Exception:
                    continue
                changed = False
                for slot in list(data):
                    if slot not in UNIT_BY_CODE:
                        data.pop(slot, None)
                        changed = True
                if changed:
                    await db.execute(
                        f"UPDATE {table} SET {col} = ? WHERE id = ?",
                        (json.dumps(data, ensure_ascii=False), row_id),
                    )
                    removed += 1
    except Exception:
        pass
    await db.commit()
    return removed


