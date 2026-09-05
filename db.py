import json
import random
import time
from typing import Optional

import aiosqlite

from game.nations import START_RESOURCES
from game.buildings import BUILDINGS

DB_PATH = "data/game.db"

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
    y INTEGER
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
    kind TEXT NOT NULL DEFAULT 'attack'
);
"""

_CREATE_SIEGES = """
CREATE TABLE IF NOT EXISTS sieges (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    attacker_vk_id INTEGER NOT NULL,
    target_vk_id INTEGER NOT NULL,
    x INTEGER NOT NULL,
    y INTEGER NOT NULL,
    army_json TEXT NOT NULL,
    started_at INTEGER NOT NULL,
    ends_at INTEGER NOT NULL,
    supplies INTEGER NOT NULL DEFAULT 100,
    status TEXT NOT NULL DEFAULT 'active'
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
    army_json TEXT NOT NULL DEFAULT '{}'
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

_CREATE_EVENT_PENDING = """
CREATE TABLE IF NOT EXISTS event_pending (
    vk_id INTEGER PRIMARY KEY,
    kind TEXT NOT NULL,
    expires_at INTEGER NOT NULL,
    data_json TEXT NOT NULL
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
    is_read INTEGER NOT NULL DEFAULT 0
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
    ts INTEGER NOT NULL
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


def _default_levels() -> dict:
    levels = {b.code: {"level": 0, "target_level": None, "ready_at": None} for b in BUILDINGS}
    levels["gorodishe"]["level"] = 1
    levels["izby"]["level"] = 1
    return levels


async def init_db() -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("PRAGMA journal_mode=WAL")
        # WAL + synchronous=NORMAL: быстрые записи фоновых задач при сохранной
        # целостности (журнал в WAL переживает падение без потери транзакций).
        await db.execute("PRAGMA synchronous=NORMAL")
        await db.execute("PRAGMA busy_timeout=5000")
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
        await db.execute(_CREATE_SIEGES)
        await db.execute(_CREATE_CLANS)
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
        await db.execute(_CREATE_CLAN_PENDING)
        await db.execute(_CREATE_EVENT_LOG)
        await db.execute(_CREATE_CARAVAN_RAIDS)
        await db.execute(_CREATE_EVENT_PENDING)
        await db.execute(_CREATE_TREASURY_LOG)
        await db.execute(_CREATE_PATROLS)
        await db.execute(_CREATE_DISCOVERIES)
        await db.execute(_CREATE_MARKET_ORDERS)
        await db.execute(_CREATE_RAID_LOG)
        await db.execute(_CREATE_CAMPS)
        await db.execute(_CREATE_NOTIFICATIONS)
        await db.execute(_CREATE_BATTLE_HISTORY)
        await _cleanup_estate_location_overflow(db)
        await _thin_wild_estates(db)
        await _migrate_trainings(db)
        cur = await db.execute("PRAGMA table_info(players)")
        cols = {row[1] for row in await cur.fetchall()}
        if "last_tick" not in cols:
            await db.execute("ALTER TABLE players ADD COLUMN last_tick INTEGER")
        if "res_frac" not in cols:
            await db.execute("ALTER TABLE players ADD COLUMN res_frac TEXT DEFAULT '{}'")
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
        cur = await db.execute("PRAGMA table_info(clans)")
        ccols = {row[1] for row in await cur.fetchall()}
        cur = await db.execute("PRAGMA table_info(clan_members)")
        cmcols = {row[1] for row in await cur.fetchall()}
        if cmcols and "role" not in cmcols:
            await db.execute(
                "ALTER TABLE clan_members ADD COLUMN role TEXT NOT NULL DEFAULT 'member'"
            )
        if "population_debt" not in cols:
            await db.execute(
                "ALTER TABLE players ADD COLUMN population_debt INTEGER NOT NULL DEFAULT 0"
            )
        if "market_trades" not in cols:
            await db.execute(
                "ALTER TABLE players ADD COLUMN market_trades INTEGER NOT NULL DEFAULT 0"
            )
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
        await db.execute("CREATE INDEX IF NOT EXISTS idx_sieges_target ON sieges(target_vk_id, status)")
        await db.execute("CREATE INDEX IF NOT EXISTS idx_garrisons_owner ON garrisons(owner_vk_id)")
        await db.execute("CREATE INDEX IF NOT EXISTS idx_clan_members_vk ON clan_members(vk_id)")
        await db.commit()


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


async def _cleanup_estate_location_overflow(db) -> int:
    """Оставляет максимум три старейших активных владения в каждой локации 10x10."""
    now = int(time.time())
    cur = await db.execute(
        "SELECT id, x, y FROM estates "
        "WHERE x IS NOT NULL AND y IS NOT NULL "
        "AND (expires_at IS NULL OR expires_at > ?) "
        "ORDER BY id ASC",
        (now,),
    )
    rows = await cur.fetchall()
    kept: dict[tuple[int, int], int] = {}
    remove: list[int] = []
    for row in rows:
        location = ((int(row[1]) // 10) * 10, (int(row[2]) // 10) * 10)
        kept[location] = kept.get(location, 0) + 1
        if kept[location] > 3:
            remove.append(int(row[0]))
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
            await db.executemany("DELETE FROM garrisons WHERE x = ? AND y = ?", coords)
        await db.commit()
        import logging
        logging.getLogger(__name__).info("estate overflow cleanup removed %d records", len(remove))
    return len(remove)


async def cleanup_estate_location_overflow() -> int:
    async with aiosqlite.connect(DB_PATH) as db:
        return await _cleanup_estate_location_overflow(db)


WILD_ESTATE_BUDGET = 100


async def _thin_wild_estates(db, cap: int = WILD_ESTATE_BUDGET) -> int:
    """Дикие (не захваченные) владения не должны зарастать по всей карте.

    Оставляем `cap` самых старых диких владений, свежие сверх квоты удаляем.
    Захваченные игроками владения не трогаем.
    """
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
            await db.executemany("DELETE FROM garrisons WHERE x = ? AND y = ?", coords)
        await db.commit()
        import logging
        logging.getLogger(__name__).info("wild estates thinned: removed %d", len(remove))
    return len(remove)


async def backup_to(path: str) -> None:
    import sqlite3

    src = sqlite3.connect(DB_PATH)
    dst = sqlite3.connect(path)
    with dst:
        src.backup(dst)
    src.close()
    dst.close()


async def demolish_building(vk_id: int, code: str) -> tuple[dict, int] | None:
    """Совместимый низкоуровневый метод сноса своего здания."""
    from game.buildings import BUILDING_BY_CODE, cost_for
    levels = await get_levels(vk_id)
    data = levels.get(code)
    building = BUILDING_BY_CODE.get(code)
    if not data or not building or code == "gorodishe" or data["level"] <= 0 or data.get("ready_at"):
        return None
    refund = {}
    for level in range(1, data["level"] + 1):
        for resource, amount in cost_for(building, level).items():
            refund[resource] = refund.get(resource, 0) + int(amount * 0.8)
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("UPDATE buildings SET level = 0, target_level = NULL, ready_at = NULL WHERE vk_id = ? AND code = ?", (vk_id, code))
        await db.commit()
    await apply_loot(vk_id, refund)
    return refund, data["level"]


async def degrade_random_building(vk_id: int) -> tuple | None:
    """Сносит 1 уровень случайного здания (кроме Городища). Возвращает (код, новый уровень)."""
    levels = await get_levels(vk_id)
    candidates = [
        code for code, d in levels.items()
        if code != "gorodishe" and d["level"] >= 1 and d.get("ready_at") is None
    ]
    if not candidates:
        return None
    code = random.choice(candidates)
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "UPDATE buildings SET level = level - 1 WHERE vk_id = ? AND code = ?",
            (vk_id, code),
        )
        await db.commit()
    new_levels = await get_levels(vk_id)
    return code, new_levels[code]["level"]


async def add_notification(vk_id: int, text: str) -> int:
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "INSERT INTO notifications (vk_id, text, created_at) VALUES (?, ?, ?)",
            (vk_id, text, int(time.time())),
        )
        await db.execute(
            "DELETE FROM notifications WHERE vk_id = ? AND id NOT IN "
            "(SELECT id FROM notifications WHERE vk_id = ? ORDER BY id DESC LIMIT 100)",
            (vk_id, vk_id),
        )
        await db.commit()
        return cur.lastrowid


async def get_notifications(vk_id: int, limit: int = 20) -> list:
    limit = max(1, min(limit, 100))
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT * FROM notifications WHERE vk_id = ? ORDER BY id DESC LIMIT ?",
            (vk_id, limit),
        )
        return [dict(row) for row in await cur.fetchall()]


async def mark_notifications_read(vk_id: int) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("UPDATE notifications SET is_read = 1 WHERE vk_id = ?", (vk_id,))
        await db.commit()


async def unread_notifications_count(vk_id: int) -> int:
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "SELECT COUNT(*) FROM notifications WHERE vk_id = ? AND is_read = 0", (vk_id,)
        )
        return (await cur.fetchone())[0]


async def clear_notifications(vk_id: int) -> None:
    """Очищает известия (уведомления) игрока."""
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("DELETE FROM notifications WHERE vk_id = ?", (vk_id,))
        await db.commit()


async def clear_history(vk_id: int) -> None:
    """Очищает летопись (записи о боях, походах и экспедициях) игрока."""
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("DELETE FROM battle_history WHERE vk_id = ?", (vk_id,))
        await db.commit()


async def add_history(vk_id: int, kind: str, icon: str, title: str, result: str = "",
                      full: str = "") -> int:
    """Запись в летопись боёв и походов игрока. Возвращает id записи.

    full — полный текст отчёта (показывается в «Вестях» и по кнопке
    «📜 Полный отчёт» из уведомления); result — краткое резюме.
    """
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "INSERT INTO battle_history (vk_id, kind, icon, title, result, full_text, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            (vk_id, kind, icon, title, result, full, int(time.time())),
        )
        await db.execute(
            "DELETE FROM battle_history WHERE vk_id = ? AND id NOT IN "
            "(SELECT id FROM battle_history WHERE vk_id = ? ORDER BY id DESC LIMIT 50)",
            (vk_id, vk_id),
        )
        await db.commit()
        return cur.lastrowid


async def get_history(vk_id: int, limit: int = 25) -> list:
    """Последние записи летописи: [{kind, icon, title, result, full_text, created_at}]."""
    limit = max(1, min(limit, 50))
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT * FROM battle_history WHERE vk_id = ? ORDER BY id DESC LIMIT ?",
            (vk_id, limit),
        )
        return [dict(row) for row in await cur.fetchall()]


async def get_history_entry(entry_id: int, vk_id: int) -> dict | None:
    """Одна запись летописи по id (только своя)."""
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT * FROM battle_history WHERE id = ? AND vk_id = ?",
            (entry_id, vk_id),
        )
        row = await cur.fetchone()
        return dict(row) if row else None


async def count_recent_wataga_raids(vk_id: int, within_sec: int) -> int:
    """Набеги ватаг по игроку за окно (дневной лимит): записи kind='raid' в летописи."""
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "SELECT COUNT(*) FROM battle_history WHERE vk_id = ? AND kind = 'raid' AND created_at >= ?",
            (vk_id, int(time.time()) - within_sec),
        )
        return (await cur.fetchone())[0]


async def get_player(vk_id: int):
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM players WHERE vk_id = ?", (vk_id,))
        return await cur.fetchone()


async def create_player(vk_id: int, name: str, nation: str) -> None:
    res = START_RESOURCES
    now = int(time.time())
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT INTO players (vk_id, name, nation, gold, wood, grain, stone, iron, silver,"
            " last_tick, city_name, menu, science_points) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (vk_id, name, nation, res["gold"], res["wood"], res["grain"],
             res["stone"], res["iron"], res["silver"], now, "Новое городище", "main",
             __import__("game.nations", fromlist=["START_SCIENCE"]).START_SCIENCE),
        )
        # Первое случайное событие — через 30–60 минут после старта.
        await db.execute(
            "INSERT OR IGNORE INTO event_log (vk_id, next_at) VALUES (?, ?)",
            (vk_id, now + random.randint(1800, 3600)),
        )
        for code, data in _default_levels().items():
            await db.execute(
                "INSERT INTO buildings (vk_id, code, level, target_level, ready_at)"
                " VALUES (?, ?, ?, ?, ?)",
                (vk_id, code, data["level"], data["target_level"], data["ready_at"]),
            )
        for slot, cnt in __import__("game.nations", fromlist=["STARTER_ARMY"]).STARTER_ARMY.items():
            await db.execute(
                "INSERT INTO armies (vk_id, slot, count) VALUES (?, ?, ?)",
                (vk_id, slot, cnt),
            )
        await db.commit()


async def get_levels(vk_id: int) -> dict:
    """{code: {'level': int, 'target_level': int|None, 'ready_at': int|None}}"""
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT code, level, target_level, ready_at FROM buildings WHERE vk_id = ?",
            (vk_id,),
        )
        rows = {r["code"]: dict(r) for r in await cur.fetchall()}
    for code, data in _default_levels().items():
        rows.setdefault(code, data)
    return rows


async def start_construction(vk_id: int, code: str, target_level: int, ready_at: int) -> None:
    """UPSERT: раньше UPDATE молча терял стройку, если строки здания не было."""
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT INTO buildings (vk_id, code, level, target_level, ready_at)"
            " VALUES (?, ?, 0, ?, ?)"
            " ON CONFLICT(vk_id, code) DO UPDATE SET target_level = ?, ready_at = ?",
            (vk_id, code, target_level, ready_at, target_level, ready_at),
        )
        await db.commit()


async def finish_constructions(vk_id: int, now: int) -> list:
    """Завершает все постройки со истёкшим сроком. Возвращает список кодов."""
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT code, target_level FROM buildings"
            " WHERE vk_id = ? AND ready_at IS NOT NULL AND ready_at <= ?",
            (vk_id, now),
        )
        done = [(r["code"], r["target_level"]) for r in await cur.fetchall()]
        for code, target in done:
            await db.execute(
                "UPDATE buildings SET level = ?, target_level = NULL, ready_at = NULL"
                " WHERE vk_id = ? AND code = ?",
                (target, vk_id, code),
            )
        await db.commit()
    return [code for code, _ in done]


async def spend_resources(vk_id: int, costs: dict) -> bool:
    if not costs:
        return True
    sets = ", ".join(f"{res} = {res} - ?" for res in costs)
    where = " AND ".join(f"{res} >= ?" for res in costs)
    params = [*costs.values(), vk_id, *costs.values()]
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            f"UPDATE players SET {sets} WHERE vk_id = ? AND {where}", params
        )
        await db.commit()
        return cur.rowcount > 0


async def save_resources(vk_id: int, res: dict, frac: dict | None = None) -> None:
    """Сохранить ресурсы игрока (и дробные остатки, если переданы)."""
    import json
    keys = list(res.keys())
    sets = ", ".join(f"{k} = ?" for k in keys)
    values = list(res.values())
    # Фракционный остаток (res_frac) хранится JSON-строкой, чтобы добыча
    # меньше 1 единицы за тик не терялась на int().
    if frac is not None:
        values.append(json.dumps(frac, ensure_ascii=False))
        sets += ", res_frac = ?"
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            f"UPDATE players SET {sets}, last_tick = ? WHERE vk_id = ?",
            [*values, int(time.time()), vk_id],
        )
        await db.commit()


async def get_army(vk_id: int) -> dict:
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "SELECT slot, count FROM armies WHERE vk_id = ? AND count > 0", (vk_id,)
        )
        return {row[0]: row[1] for row in await cur.fetchall()}


async def add_army(vk_id: int, slot: str, delta: int) -> None:
    from game.units import UNIT_BY_CODE
    # Юнит мог быть удалён из игры (например, «Уникальное войско»).
    # Такие слоты не создаём и не возвращаем, чтобы старые данные не ломали тики.
    if slot not in UNIT_BY_CODE:
        return
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT INTO armies (vk_id, slot, count) VALUES (?, ?, MAX(0, ?))"
            " ON CONFLICT(vk_id, slot) DO UPDATE SET count = MAX(0, count + ?)",
            (vk_id, slot, delta, delta),
        )
        await db.commit()


async def set_army(vk_id: int, army: dict) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("DELETE FROM armies WHERE vk_id = ?", (vk_id,))
        for slot, count in army.items():
            if count > 0:
                await db.execute(
                    "INSERT INTO armies (vk_id, slot, count) VALUES (?, ?, ?)",
                    (vk_id, slot, count),
                )
        await db.commit()


async def get_training(vk_id: int):
    """Самый ранний активный найм (для обратной совместимости)."""
    rows = await get_trainings(vk_id)
    return rows[0] if rows else None


async def get_trainings(vk_id: int) -> list:
    """Все активные наймы игрока, по порядку готовности."""
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT * FROM trainings WHERE vk_id = ? ORDER BY ready_at", (vk_id,))
        rows = await cur.fetchall()
        return [dict(r) for r in rows]


async def count_active_trainings(vk_id: int) -> int:
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "SELECT COUNT(*) AS c FROM trainings WHERE vk_id = ?", (vk_id,))
        row = await cur.fetchone()
        return int(row[0])


async def start_training(vk_id: int, slot: str, count: int, ready_at: int) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT INTO trainings (vk_id, slot, count, ready_at) VALUES (?, ?, ?, ?)",
            (vk_id, slot, count, ready_at),
        )
        await db.commit()


async def finish_trainings_due(now: int) -> list:
    """Завершает все созревшие наймы. Возвращает [(vk_id, slot, count)]."""
    out = []
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM trainings WHERE ready_at <= ?", (now,))
        rows = await cur.fetchall()
        for r in rows:
            await db.execute(
                "INSERT INTO armies (vk_id, slot, count) VALUES (?, ?, ?)"
                " ON CONFLICT(vk_id, slot) DO UPDATE SET count = count + ?",
                (r["vk_id"], r["slot"], r["count"], r["count"]),
            )
            await db.execute("DELETE FROM trainings WHERE id = ?", (r["id"],))
            out.append((r["vk_id"], r["slot"], r["count"]))
        await db.commit()
    return out


async def finish_buildings_due(now: int) -> dict:
    """Глобальное завершение строек. Возвращает {vk_id: [codes]}."""
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT vk_id, code, target_level FROM buildings"
            " WHERE ready_at IS NOT NULL AND ready_at <= ?",
            (now,),
        )
        rows = await cur.fetchall()
        result = {}
        for r in rows:
            result.setdefault(r["vk_id"], []).append(r["code"])
            await db.execute(
                "UPDATE buildings SET level = ?, target_level = NULL, ready_at = NULL"
                " WHERE vk_id = ? AND code = ?",
                (r["target_level"], r["vk_id"], r["code"]),
            )
        await db.commit()
    return result


async def set_city_name(vk_id: int, name: str) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("UPDATE players SET city_name = ? WHERE vk_id = ?", (name, vk_id))
        await db.commit()


async def set_menu(vk_id: int, menu: str) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("UPDATE players SET menu = ? WHERE vk_id = ?", (menu, vk_id))
        await db.commit()


async def get_sciences(vk_id: int) -> set:
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("SELECT code FROM sciences WHERE vk_id = ?", (vk_id,))
        return {row[0] for row in await cur.fetchall()}


async def learn_science(vk_id: int, code: str) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("INSERT OR IGNORE INTO sciences (vk_id, code) VALUES (?, ?)", (vk_id, code))
        await db.commit()


async def get_research(vk_id: int):
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM researches WHERE vk_id = ?", (vk_id,))
        row = await cur.fetchone()
        return dict(row) if row else None


async def start_research(vk_id: int, code: str, ready_at: int) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT INTO researches (vk_id, code, ready_at) VALUES (?, ?, ?)"
            " ON CONFLICT(vk_id) DO UPDATE SET code = ?, ready_at = ?",
            (vk_id, code, ready_at, code, ready_at),
        )
        await db.commit()


async def finish_researches_due(now: int, vk_id: int | None = None) -> list:
    """Завершает созревшие исследования. Возвращает [(vk_id, code)]."""
    out = []
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        if vk_id is not None:
            cur = await db.execute(
                "SELECT * FROM researches WHERE ready_at <= ? AND vk_id = ?", (now, vk_id)
            )
        else:
            cur = await db.execute("SELECT * FROM researches WHERE ready_at <= ?", (now,))
        rows = await cur.fetchall()
        for r in rows:
            await learn_science(r["vk_id"], r["code"])
            await db.execute("DELETE FROM researches WHERE vk_id = ?", (r["vk_id"],))
            out.append((r["vk_id"], r["code"]))
        await db.commit()
    return out


async def get_expedition(vk_id: int):
    rows = await get_expeditions(vk_id)
    return rows[0] if rows else None


async def get_expeditions(vk_id: int) -> list:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT rowid AS expedition_id, * FROM expeditions WHERE vk_id = ? ORDER BY rowid", (vk_id,))
        return [dict(r) for r in await cur.fetchall()]


async def start_expedition(vk_id: int, tier: int, ready_at: int, army: dict | None = None, x: int | None = None, y: int | None = None) -> None:
    army_json = json.dumps(army or {})
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT INTO expeditions (vk_id, tier, ready_at, army_json, x, y) VALUES (?, ?, ?, ?, ?, ?)",
            (vk_id, tier, ready_at, army_json, x, y),
        )
        await db.commit()


async def finish_expeditions_due(now: int, vk_id: int | None = None) -> list:
    """Завершает созревшие экспедиции. Возвращает [(vk_id, tier)].

    Забирает миссии АТОМАРНО одним DELETE…RETURNING: этот finisher вызывается и
    экспедиционным фоновым задачником, и живым тиком игрока при каждом сообщении.
    Если разовьётся гонка (обе ветки обработают одну миссию), награду раздали бы
    дважды. Одиночный DELETE…RETURNING гарантирует, что миссию забирает ровно один
    вызов — параллельный вернёт пустоту и награду не применит.
    """
    out = []
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        if vk_id is not None:
            cur = await db.execute(
                "DELETE FROM expeditions WHERE rowid IN (SELECT rowid FROM expeditions"
                " WHERE ready_at <= ? AND vk_id = ?)"
                " RETURNING rowid AS expedition_rowid, *",
                (now, vk_id),
            )
        else:
            cur = await db.execute(
                "DELETE FROM expeditions WHERE rowid IN (SELECT rowid FROM expeditions"
                " WHERE ready_at <= ?)"
                " RETURNING rowid AS expedition_rowid, *",
                (now,),
            )
        rows = await cur.fetchall()
        for r in rows:
            # Старые базы могли быть созданы без id; rowid существует всегда.
            await db.execute(
                "UPDATE players SET expeditions_done = expeditions_done + 1 WHERE vk_id = ?",
                (r["vk_id"],),
            )
            out.append({"vk_id": r["vk_id"], "tier": r["tier"], "army": json.loads(r["army_json"] or '{}'), "x": r["x"], "y": r["y"], "id": r["expedition_rowid"]})
        await db.commit()
    return out


async def get_artefacts(vk_id: int) -> dict:
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "SELECT code, count FROM artefacts WHERE vk_id = ? AND count > 0", (vk_id,)
        )
        return {row[0]: row[1] for row in await cur.fetchall()}


async def add_artefact(vk_id: int, code: str, delta: int = 1) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT INTO artefacts (vk_id, code, count) VALUES (?, ?, ?)"
            " ON CONFLICT(vk_id, code) DO UPDATE SET count = count + ?",
            (vk_id, code, delta, delta),
        )
        await db.commit()


async def return_expedition_army(vk_id: int, army: dict, losses: dict) -> None:
    """Возвращает выживших из конкретной экспедиции, не затирая городскую армию."""
    async with aiosqlite.connect(DB_PATH) as db:
        for slot, sent in army.items():
            alive = max(0, int(sent) - int(losses.get(slot, 0)))
            if alive:
                await db.execute(
                    "INSERT INTO armies (vk_id, slot, count) VALUES (?, ?, ?) "
                    "ON CONFLICT(vk_id, slot) DO UPDATE SET count = count + excluded.count",
                    (vk_id, slot, alive),
                )
        await db.commit()


async def apply_expedition_rewards(vk_id: int, report: dict) -> dict:
    """Применяет добычу экспедиции к игроку (10% — в казну братчины).

    Возвращает свежего игрока.
    """
    res = dict(report.get("resources", {}))
    if report.get("silver"):
        res["silver"] = res.get("silver", 0) + report["silver"]
    tithe = await apply_robbery_loot(vk_id, res)
    if tithe:
        report["tithe"] = tithe
    if report.get("obereg"):
        await add_artefact(vk_id, "obereg_rod")
    if report.get("artefact"):
        await add_artefact(vk_id, report["artefact"])
    # Потери применяются к составу экспедиции в tick/expedition_sweeper.
    # Здесь нельзя списывать их из текущей армии города: это уничтожало
    # войско, нанятое после отправки похода.
    return await get_player(vk_id)


async def get_market_orders(resource: str | None = None) -> list:
    from game.market import MARKET_ORDER_TTL_SEC
    min_created = int(time.time()) - MARKET_ORDER_TTL_SEC
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        if resource:
            cur = await db.execute(
                "SELECT * FROM market_orders WHERE remaining > 0 AND resource = ? AND created_at >= ? ORDER BY id",
                (resource, min_created),
            )
        else:
            cur = await db.execute(
                "SELECT * FROM market_orders WHERE remaining > 0 AND created_at >= ? ORDER BY id",
                (min_created,),
            )
        return [dict(row) for row in await cur.fetchall()]


async def create_market_order(vk_id: int, resource: str, amount: int, price: int) -> int:
    import config as _cfg
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("SELECT COUNT(*) FROM market_orders WHERE seller_vk_id = ? AND remaining > 0", (vk_id,))
        row = await cur.fetchone()
        if (row[0] or 0) >= _cfg.MARKET_MAX_LOTS:
            return -1
        cur = await db.execute(f"UPDATE players SET {resource} = {resource} - ? WHERE vk_id = ? AND {resource} >= ?", (amount, vk_id, amount))
        if cur.rowcount == 0:
            await db.rollback()
            return 0
        cur = await db.execute("INSERT INTO market_orders (seller_vk_id, resource, amount, remaining, price, created_at) VALUES (?, ?, ?, ?, ?, ?)", (vk_id, resource, amount, amount, price, int(time.time())))
        await db.execute("UPDATE players SET market_trades = market_trades + 1 WHERE vk_id = ?", (vk_id,))
        await db.commit()
        return cur.lastrowid


async def get_market_order(order_id: int):
    """Получить лот рынка по ID."""
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM market_orders WHERE id = ?", (order_id,))
        row = await cur.fetchone()
        return dict(row) if row else None


async def cancel_market_order(seller_vk_id: int, order_id: int) -> None:
    """Продавец снимает свой лот с продажи: остаток возвращается в казну."""
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT * FROM market_orders WHERE id = ? AND seller_vk_id = ?", (order_id, seller_vk_id)
        )
        order = await cur.fetchone()
        if order is None:
            return
        rest = order["remaining"]
        if rest > 0:
            await db.execute(
                "UPDATE players SET {} = {} + ? WHERE vk_id = ?".format(order["resource"], order["resource"]),
                (rest, seller_vk_id),
            )
        await db.execute("UPDATE market_orders SET remaining = 0 WHERE id = ?", (order_id,))
        await db.commit()


async def expire_market_orders(now: int | None = None) -> int:
    """Лоты, висящие дольше MARKET_ORDER_TTL_SEC, снимаются: остаток возвращается.

    Возвращает число смещённых лотов."""
    from game.market import MARKET_ORDER_TTL_SEC
    now = now or int(time.time())
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT * FROM market_orders WHERE remaining > 0 AND created_at < ?", (now - MARKET_ORDER_TTL_SEC,)
        )
        expired = [dict(r) for r in await cur.fetchall()]
        for order in expired:
            await db.execute(
                "UPDATE players SET {} = {} + ? WHERE vk_id = ?".format(order["resource"], order["resource"]),
                (order["remaining"], order["seller_vk_id"]),
            )
            await db.execute("UPDATE market_orders SET remaining = 0 WHERE id = ?", (order["id"],))
        await db.commit()
        return len(expired)


async def buy_market_order(buyer_vk_id: int, order_id: int, amount: int) -> tuple[bool, int, int]:
    """Покупка лота. Возвращает (успех, сумма_золота, seller_vk_id)."""
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        order = await (await db.execute("SELECT * FROM market_orders WHERE id = ? AND remaining > 0", (order_id,))).fetchone()
        if order is None or order["seller_vk_id"] == buyer_vk_id:
            return False, 0, 0
        seller_id = order["seller_vk_id"]
        amount = min(amount, order["remaining"])
        total = amount * order["price"]
        cur = await db.execute("UPDATE players SET gold = gold - ? WHERE vk_id = ? AND gold >= ?", (total, buyer_vk_id, total))
        if cur.rowcount == 0:
            await db.rollback()
            return False, 0, seller_id
        await db.execute("UPDATE players SET gold = gold + ? WHERE vk_id = ?", (total, seller_id))
        await db.execute(f"UPDATE players SET {order['resource']} = {order['resource']} + ? WHERE vk_id = ?", (amount, buyer_vk_id))
        await db.execute("UPDATE market_orders SET remaining = remaining - ? WHERE id = ? AND remaining >= ?", (amount, order_id, amount))
        await db.execute("UPDATE players SET market_trades = market_trades + 1 WHERE vk_id = ?", (buyer_vk_id,))
        await db.commit()
        return True, total, seller_id


async def get_estates(vk_id: int) -> list:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM estates WHERE vk_id = ? AND (expires_at IS NULL OR expires_at > ?) ORDER BY id", (vk_id, int(time.time())))
        return [dict(r) for r in await cur.fetchall()]


async def add_estate(vk_id: int, estate_type: str, tier: int, x: int | None = None, y: int | None = None, expires_at: int | None = None) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT INTO estates (vk_id, type, tier, x, y, expires_at) VALUES (?, ?, ?, ?, ?, ?)",
            (vk_id, estate_type, tier, x, y, expires_at or int(time.time()) + random.randint(7, 30) * 86400),
        )
        await db.commit()


async def remove_random_estate(vk_id: int) -> dict | None:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT * FROM estates WHERE vk_id = ? ORDER BY RANDOM() LIMIT 1", (vk_id,)
        )
        row = await cur.fetchone()
        if row is None:
            return None
        await db.execute("DELETE FROM estates WHERE id = ?", (row["id"],))
        if row["x"] is not None and row["y"] is not None:
            await db.execute("DELETE FROM garrisons WHERE x = ? AND y = ?", (row["x"], row["y"]))
        await db.commit()
        return dict(row)


async def get_estate_at(x: int, y: int):
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM estates WHERE x = ? AND y = ? AND (expires_at IS NULL OR expires_at > ?)", (x, y, int(time.time())))
        row = await cur.fetchone()
        return dict(row) if row else None


async def create_wild_estate(x: int, y: int, estate_type: str, tier: int, expires_at: int) -> int | None:
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("SELECT id FROM estates WHERE x = ? AND y = ? AND (expires_at IS NULL OR expires_at > ?)", (x, y, int(time.time())))
        if await cur.fetchone():
            return None
        # Локация — фиксированный квадрат 10×10. Лимит применяется
        # ко всем записям, включая захваченные владения.
        lx, ly = (x // 10) * 10, (y // 10) * 10
        cur = await db.execute(
            "SELECT COUNT(*) FROM estates WHERE x >= ? AND x < ? AND y >= ? AND y < ?",
            (lx, lx + 10, ly, ly + 10),
        )
        if (await cur.fetchone())[0] >= 3:
            return None
        cur = await db.execute("INSERT INTO estates (vk_id, type, tier, x, y, expires_at) VALUES (?, ?, ?, ?, ?, ?)", (0, estate_type, tier, x, y, expires_at))
        await db.commit()
        return cur.lastrowid


async def count_wild_estates(now: int) -> int:
    """Сколько сейчас диких (ничейных) владений на карте."""
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "SELECT COUNT(*) FROM estates WHERE vk_id = 0 AND (expires_at IS NULL OR expires_at > ?)",
            (now,),
        )
        return (await cur.fetchone())[0]


async def count_wild_silver_estates(now: int) -> int:
    """Сколько на карте диких серебряных владений (варниц) — их лимит отдельный."""
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "SELECT COUNT(*) FROM estates WHERE vk_id = 0 AND (expires_at IS NULL OR expires_at > ?) "
            "AND type IN ('varnitsa', 'solyanaya_varnitsa')",
            (now,),
        )
        return (await cur.fetchone())[0]


async def _location_has_capacity(db, x: int, y: int) -> bool:
    lx, ly = (x // 10) * 10, (y // 10) * 10
    cur = await db.execute(
        "SELECT COUNT(*) FROM estates WHERE x >= ? AND x < ? AND y >= ? AND y < ?",
        (lx, lx + 10, ly, ly + 10),
    )
    return (await cur.fetchone())[0] < 3


async def claim_estate(estate_id: int, vk_id: int) -> bool:
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("UPDATE estates SET vk_id = ? WHERE id = ? AND vk_id = 0 AND (expires_at IS NULL OR expires_at > ?)", (vk_id, estate_id, int(time.time())))
        await db.commit()
        return cur.rowcount > 0


async def transfer_estate(estate_id: int, old_vk_id: int, new_vk_id: int) -> bool:
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("UPDATE estates SET vk_id = ? WHERE id = ? AND vk_id = ? AND (expires_at IS NULL OR expires_at > ?)", (new_vk_id, estate_id, old_vk_id, int(time.time())))
        await db.commit()
        return cur.rowcount > 0


async def get_estates_in_area(x0: int, y0: int, x1: int, y1: int) -> list:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT * FROM estates WHERE x BETWEEN ? AND ? AND y BETWEEN ? AND ? "
            "AND (expires_at IS NULL OR expires_at > ?) ORDER BY id ASC",
            (x0, x1, y0, y1, int(time.time())),
        )
        return [dict(r) for r in await cur.fetchall()]


async def cleanup_estates_in_area(x0: int, y0: int, x1: int, y1: int) -> int:
    """Удаляет владения сверх трёх в каждой 10×10 локации заданного кадра."""
    now = int(time.time())
    async with aiosqlite.connect(DB_PATH) as conn:
        conn.row_factory = aiosqlite.Row
        cur = await conn.execute(
            "SELECT id, x, y FROM estates WHERE x BETWEEN ? AND ? AND y BETWEEN ? AND ? "
            "AND (expires_at IS NULL OR expires_at > ?) ORDER BY id ASC",
            (x0, x1, y0, y1, now),
        )
        rows = await cur.fetchall()
        seen = {}
        remove = []
        for row in rows:
            key = ((row['x'] // 10) * 10, (row['y'] // 10) * 10)
            seen[key] = seen.get(key, 0) + 1
            if seen[key] > 3:
                remove.append((row['id'],))
        if remove:
            coords = [(row['x'], row['y']) for row in rows if row['id'] in [r[0] for r in remove]]
            await conn.executemany("DELETE FROM estates WHERE id = ?", remove)
            if coords:
                await conn.executemany("DELETE FROM garrisons WHERE x = ? AND y = ?", coords)
            await conn.commit()
        return len(remove)


async def get_players_ids(min_created_hours: float = 0) -> list:
    async with aiosqlite.connect(DB_PATH) as db:
        if min_created_hours > 0:
            cur = await db.execute(
                "SELECT vk_id FROM players"
                " WHERE created_at <= datetime('now', ?)",
                (f"-{min_created_hours} hours",),
            )
        else:
            cur = await db.execute("SELECT vk_id FROM players")
        return [r[0] for r in await cur.fetchall()]


async def get_all_players() -> list:
    """Возвращает список всех игроков (dict)."""
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM players")
        return [dict(r) for r in await cur.fetchall()]


async def execute_update(sql: str, params: tuple = ()) -> None:
    """Выполняет UPDATE/DELETE запрос."""
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(sql, params)
        await db.commit()


async def get_players_with_pending(now: int) -> list:
    """vk_id игроков, у которых есть что завершиться в фоне.

    Только такие нуждаются в фоновом тике: созрела стройка/найм/исследование,
    вернулась экспедиция/разведка/патруль/шпион/поход/караван, идёт осада или
    не пройдена цепочка поручений. Игроки без активных таймеров и с пройденными
    поручениями тикаются лениво — при следующем сообщении.
    """
    async with aiosqlite.connect(DB_PATH) as db:
        try:
            cur = await db.execute(
                "SELECT DISTINCT vk_id FROM ("
                "  SELECT vk_id FROM buildings WHERE ready_at IS NOT NULL AND ready_at <= ?"
                "  UNION SELECT vk_id FROM trainings WHERE ready_at <= ?"
                "  UNION SELECT vk_id FROM researches WHERE ready_at <= ?"
                "  UNION SELECT vk_id FROM expeditions WHERE ready_at <= ?"
                "  UNION SELECT vk_id FROM scouts WHERE ready_at <= ?"
                "  UNION SELECT vk_id FROM patrols WHERE ready_at <= ?"
                "  UNION SELECT vk_id FROM spies WHERE ready_at <= ?"
                "  UNION SELECT vk_id FROM marches WHERE ready_at <= ?"
                "  UNION SELECT attacker_vk_id AS vk_id FROM sieges WHERE status = 'active'"
                "  UNION SELECT target_vk_id AS vk_id FROM sieges WHERE status = 'active'"
                "  UNION SELECT vk_from AS vk_id FROM transfers WHERE ready_at <= ?"
                "  UNION SELECT vk_id FROM players WHERE quest_step < 10"
                ")",
                # quest_step < 10 — порог «поручения ещё не все пройдены»
                # (совпадает с len(QUESTS) в game/quests.py).
                (now, now, now, now, now, now, now, now, now),
            )
            return [r[0] for r in await cur.fetchall()]
        except Exception:
            # Очень старая база без каких-то таблиц — откат на полный обход.
            return await get_players_ids()


async def get_pending_raids(vk_id: int) -> list:
    """Ожидающие набеги ватаг на город игрока, ближайшие первыми."""
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT id, power, arrive_at, x, y FROM raids WHERE vk_id = ? ORDER BY arrive_at",
            (vk_id,),
        )
        return [dict(r) for r in await cur.fetchall()]


async def schedule_raid(vk_id: int, power: int, arrive_at: int,
                        x: int = 0, y: int = 0) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT INTO raids (vk_id, power, arrive_at, x, y) VALUES (?, ?, ?, ?, ?)",
            (vk_id, power, arrive_at, x, y),
        )
        await db.commit()


async def get_camp_at(x: int, y: int):
    """Лагерь ватаги в точке или None."""
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM camps WHERE x = ? AND y = ?", (x, y))
        row = await cur.fetchone()
        return dict(row) if row else None


async def get_camps() -> list:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM camps")
        return [dict(r) for r in await cur.fetchall()]


async def get_camps_in_area(x0: int, y0: int, x1: int, y1: int) -> list:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT * FROM camps WHERE x BETWEEN ? AND ? AND y BETWEEN ? AND ?",
            (x0, x1, y0, y1),
        )
        return [dict(r) for r in await cur.fetchall()]


async def camps_count() -> int:
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("SELECT COUNT(*) FROM camps")
        return (await cur.fetchone())[0]


async def spawn_camp(x: int, y: int, power: int) -> int:
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "INSERT INTO camps (x, y, power, created_at) VALUES (?, ?, ?, ?)",
            (x, y, power, int(time.time())),
        )
        await db.commit()
        return cur.lastrowid


async def remove_camp(camp_id: int) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("DELETE FROM camps WHERE id = ?", (camp_id,))
        await db.commit()


async def pop_due_raids(now: int) -> list:
    """Забирает созревшие набеги. Возвращает [(id, vk_id, power)].
    Атомарно: DELETE…RETURNING — каждая строка достаётся ровно одному вызову,
    второй конкурентный вызов получает пустоту."""
    out = []
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "DELETE FROM raids WHERE arrive_at <= ? RETURNING id, vk_id, power", (now,)
        )
        rows = await cur.fetchall()
        out = [(r["id"], r["vk_id"], r["power"]) for r in rows]
        await db.commit()
    return out


def _raid_slot_losses(army: dict, total_lost: int) -> dict:
    """Распределяет total_lost потерь по родам войск пропорционально составу.

    Слабый род с парой бойцов может потерять ноль — бой не выкашивает
    «по одному с каждого рода»: потери ложатся на самые многочисленные ряды.
    """
    if total_lost <= 0:
        return {}
    present = {s: c for s, c in army.items() if c > 0}
    total = sum(present.values())
    if total <= 0:
        return {}
    total_lost = min(total_lost, total)
    exact = {s: c * total_lost / total for s, c in present.items()}
    base = {s: int(v) for s, v in exact.items()}
    remain = total_lost - sum(base.values())
    order = sorted(exact, key=lambda s: (exact[s] - int(exact[s]), random.random()), reverse=True)
    for s in order:
        if remain <= 0:
            break
        if base[s] < present[s]:
            base[s] += 1
            remain -= 1
    return {s: n for s, n in base.items() if n > 0}


async def apply_raid_result(vk_id: int, report: dict) -> dict:
    """Применяет исход набега: грабёж казны и потери войска.

    В report дополнительно кладутся фактические потери и лечение
    (report['losses'], report['saved']) и разграбленное (report['loot']),
    чтобы отчёт игроку совпадал со списанным из базы.
    """
    player = await get_player(vk_id)
    share = report["loot_share"]
    troop_share = report["troop_share"]
    res = {}
    loot = {}
    if not report["won"]:
        for k in ("gold", "wood", "grain", "stone", "iron"):
            res[k] = int(player[k] * (1 - share))
            if res[k] < player[k]:
                loot[k] = player[k] - res[k]
    else:
        res = {k: player[k] for k in ("gold", "wood", "grain", "stone", "iron")}
    report["loot"] = loot
    new_silver = player["silver"] + (1 if report.get("silver_trophy") else 0)
    keys = list(res.keys())
    sets = ", ".join(f"{k} = ?" for k in keys)
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            f"UPDATE players SET {sets}, silver = ? WHERE vk_id = ?",
            [*res.values(), new_silver, vk_id],
        )
        await db.commit()
    army = await get_army(vk_id)
    total = sum(army.values())
    losses = {}
    if troop_share > 0 and total > 0:
        # Округление потерь: у целой армии урон ложится честной долей,
        # а не «процентом с каждого рода по отдельности».
        lost_total = int(round(total * troop_share))
        if random.random() < (total * troop_share - int(total * troop_share)):
            lost_total += 1
        if not report["won"]:
            lost_total = max(1, lost_total)  # разгром не бывает бескровным
        losses = _raid_slot_losses(army, lost_total)
    saved = {}
    if losses:
        # Лекари в городе вытаскивают раненых из сечи — как в обычном бою.
        from game.battle import apply_wounds
        losses, saved = apply_wounds(losses, army)
    for slot, lost in losses.items():
        if lost > 0:
            await add_army(vk_id, slot, -min(lost, army.get(slot, 0)))
    report["losses"] = losses
    report["saved"] = saved
    estates_hit = await remove_random_estate(vk_id) if not report["won"] and random.random() < 0.25 else None
    fresh = await get_player(vk_id)
    fresh = dict(fresh)
    fresh["lost_estate"] = estates_hit
    return fresh


async def set_coords(vk_id: int, x: int, y: int) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "UPDATE players SET map_x = ?, map_y = ? WHERE vk_id = ?", (x, y, vk_id)
        )
        await db.commit()


async def get_all_city_coords() -> dict:
    """{vk_id: (x, y)} для занятых клеток."""
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "SELECT vk_id, map_x, map_y FROM players WHERE map_x IS NOT NULL AND map_y IS NOT NULL"
        )
        return {row[0]: (row[1], row[2]) for row in await cur.fetchall()}


async def get_cities_in_area(x0: int, y0: int, x1: int, y1: int) -> list:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT vk_id, city_name, nation, name, map_x, map_y FROM players"
            " WHERE map_x BETWEEN ? AND ? AND map_y BETWEEN ? AND ?",
            (x0, x1, y0, y1),
        )
        return [dict(r) for r in await cur.fetchall()]


async def get_city_at(x: int, y: int):
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT * FROM players WHERE map_x = ? AND map_y = ?", (x, y)
        )
        return await cur.fetchone()


async def get_scout(vk_id: int):
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM scouts WHERE vk_id = ?", (vk_id,))
        row = await cur.fetchone()
        return dict(row) if row else None


async def start_scout(vk_id: int, x: int, y: int, ready_at: int) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT INTO scouts (vk_id, x, y, ready_at) VALUES (?, ?, ?, ?)"
            " ON CONFLICT(vk_id) DO UPDATE SET x = ?, y = ?, ready_at = ?",
            (vk_id, x, y, ready_at, x, y, ready_at),
        )
        await db.commit()


async def finish_scouts_due(now: int) -> list:
    """Возвращает [(vk_id, x, y)] созревших разведок.

    Забирает разведки АТОМАРНО одним DELETE…RETURNING и считает их в
    players.scouts_done — как экспедиции, чтобы поручение «первая разведка»
    могло опираться на счётчик, а не на побочные эффекты.
    """
    out = []
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "DELETE FROM scouts WHERE ready_at <= ?"
            " RETURNING vk_id, x, y",
            (now,),
        )
        rows = await cur.fetchall()
        for r in rows:
            await db.execute(
                "UPDATE players SET scouts_done = scouts_done + 1 WHERE vk_id = ?",
                (r["vk_id"],),
            )
            out.append((r["vk_id"], r["x"], r["y"]))
        await db.commit()
    return out


async def start_march(vk_id: int, x: int, y: int, army: dict, ready_at: int,
                      kind: str = "attack") -> dict:
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "INSERT INTO marches (vk_id, x, y, army_json, ready_at, kind)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            (vk_id, x, y, json.dumps(army), ready_at, kind),
        )
        await db.commit()
        return {"id": cur.lastrowid, "vk_id": vk_id, "x": x, "y": y,
                "army": dict(army), "ready_at": ready_at, "kind": kind}


async def schedule_return(vk_id: int, x: int, y: int, army: dict, ready_at: int) -> None:
    """Обратный марш: войско возвращается из (x,y) домой через время пути."""
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT INTO marches (vk_id, x, y, army_json, ready_at, kind)"
            " VALUES (?, ?, ?, ?, ?, 'return')",
            (vk_id, x, y, json.dumps({s: c for s, c in army.items() if c}), ready_at),
        )
        await db.commit()


async def create_siege(attacker_vk_id: int, target_vk_id: int, x: int, y: int, army: dict, started_at: int, ends_at: int, supplies: int = 100) -> int:
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "INSERT INTO sieges (attacker_vk_id, target_vk_id, x, y, army_json, started_at, ends_at, supplies) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (attacker_vk_id, target_vk_id, x, y, json.dumps(army), started_at, ends_at, supplies),
        )
        await db.commit()
        return cur.lastrowid


async def get_siege_for_target(target_vk_id: int):
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM sieges WHERE target_vk_id = ? AND status = 'active' ORDER BY id LIMIT 1", (target_vk_id,))
        row = await cur.fetchone()
        if not row:
            return None
        result = dict(row)
        result["army"] = json.loads(result.pop("army_json"))
        return result


async def get_sieges_for_player(vk_id: int) -> list:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM sieges WHERE (attacker_vk_id = ? OR target_vk_id = ?) AND status = 'active' ORDER BY id", (vk_id, vk_id))
        result = []
        for row in await cur.fetchall():
            item = dict(row)
            item["army"] = json.loads(item.pop("army_json"))
            result.append(item)
        return result


async def update_siege(siege_id: int, *, supplies: int | None = None, status: str | None = None, army: dict | None = None) -> None:

    fields, values = [], []
    if supplies is not None:
        fields.append("supplies = ?"); values.append(max(0, int(supplies)))
    if status is not None:
        fields.append("status = ?"); values.append(status)
    if army is not None:
        fields.append("army_json = ?"); values.append(json.dumps(army))
    if not fields:
        return
    values.append(siege_id)
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("UPDATE sieges SET " + ", ".join(fields) + " WHERE id = ?", values)
        await db.commit()


async def get_active_sieges() -> list:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM sieges WHERE status = 'active' ORDER BY id")
        result = []
        for row in await cur.fetchall():
            item = dict(row)
            item["army"] = json.loads(item.pop("army_json"))
            result.append(item)
        return result


async def get_march(vk_id: int):
    """Первый активный поход игрока (для совместимости)."""
    marches = await get_marches(vk_id)
    return marches[0] if marches else None


async def get_marches(vk_id: int) -> list:
    """Все активные походы игрока."""
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM marches WHERE vk_id = ? ORDER BY id", (vk_id,))
        out = []
        for r in await cur.fetchall():
            d = dict(r)
            d["army"] = json.loads(d.pop("army_json"))
            out.append(d)
        return out


async def get_army_in_marches(vk_id: int) -> dict:
    """Суммарное войско по всем активным походам игрока."""
    total = {}
    for march in await get_marches(vk_id):
        for slot, count in march["army"].items():
            total[slot] = total.get(slot, 0) + count
    return total


async def get_army_busy(vk_id: int) -> dict:
    """Войско, уже ушедшее в походы и экспедиции (занято)."""
    import json as _json
    total = await get_army_in_marches(vk_id)
    for exp in await get_expeditions(vk_id):
        army = exp.get("army")
        if army is None and exp.get("army_json"):
            army = _json.loads(exp["army_json"])
        for slot, count in (army or {}).items():
            total[slot] = total.get(slot, 0) + count
    return total


async def finish_marches_due(now: int) -> list:
    """Возвращает [{vk_id, x, y, army, kind}] созревших походов."""
    out = []
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM marches WHERE ready_at <= ? ORDER BY id", (now,))
        rows = await cur.fetchall()
        for r in rows:
            await db.execute("DELETE FROM marches WHERE id = ?", (r["id"],))
            out.append({
                "vk_id": r["vk_id"],
                "x": r["x"],
                "y": r["y"],
                "army": json.loads(r["army_json"]),
                "kind": r["kind"] if "kind" in r.keys() else "attack",
            })
        await db.commit()
    return out


async def apply_losses(vk_id: int, losses: dict) -> None:
    for slot, lost in losses.items():
        army = await get_army(vk_id)
        if army.get(slot):
            await add_army(vk_id, slot, -min(lost, army[slot]))


async def schedule_transfer(vk_from: int, x: int, y: int, res: dict, ready_at: int) -> int:
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "INSERT INTO transfers (vk_from, x, y, res_json, ready_at, created_at, kind)"
            " VALUES (?, ?, ?, ?, ?, ?, 'transfer')",
            (vk_from, x, y, json.dumps(res), ready_at, int(time.time())),
        )
        await db.commit()
        return cur.lastrowid


async def schedule_market_transport(vk_from: int, x: int, y: int, res: dict,
                                    army: dict, ready_at: int) -> int:
    """Доставка покупки с рынка: обозники с охраной везут товар обратно.

    army — обозники и охрана, которые физически ушли из города (возвращаются
    вместе с покупкой).
    """
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "INSERT INTO transfers (vk_from, x, y, res_json, ready_at, created_at, kind, army_json)"
            " VALUES (?, ?, ?, ?, ?, ?, 'market', ?)",
            (vk_from, x, y, json.dumps(res), ready_at, int(time.time()),
             json.dumps({s: c for s, c in army.items() if c})),
        )
        await db.commit()
        return cur.lastrowid


async def count_recent_transfers(vk_from: int, window_sec: int = 24 * 3600) -> int:
    """Сколько караванов игрок отправил за последние сутки."""
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "SELECT COUNT(*) FROM transfers WHERE vk_from = ? AND created_at >= ?",
            (vk_from, int(time.time()) - window_sec),
        )
        row = await cur.fetchone()
        return row[0] or 0


async def get_transfers(vk_from: int) -> list:
    """Активные караваны игрока: [{x, y, res, ready_at}]."""
    out = []
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT * FROM transfers WHERE vk_from = ? ORDER BY id", (vk_from,)
        )
        for r in await cur.fetchall():
            out.append({
                "x": r["x"], "y": r["y"],
                "res": json.loads(r["res_json"]), "ready_at": r["ready_at"],
            })
    return out


async def finish_transfers_due(now: int) -> list:
    """Возвращает [{vk_from, x, y, res, kind, army}] доставленных караванов.
    Атомарно: DELETE…RETURNING — каждый караван достаётся ровно одному вызову."""
    out = []
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "DELETE FROM transfers WHERE ready_at <= ? RETURNING vk_from, x, y, res_json, kind, army_json", (now,)
        )
        rows = await cur.fetchall()
        out = [{
            "vk_from": r["vk_from"],
            "x": r["x"],
            "y": r["y"],
            "res": json.loads(r["res_json"]),
            "kind": r["kind"] if "kind" in r.keys() else "transfer",
            "army": json.loads(r["army_json"] if "army_json" in r.keys() else "{}"),
        } for r in rows]
        await db.commit()
    return out


async def create_clan(leader_vk_id: int, name: str) -> int:
    async with aiosqlite.connect(DB_PATH) as db:
        # Сначала чистим осиротевшие членства лидера (ряд в clan_members, клан уже удалён)
        # — иначе UNIQUE по vk_id блокирует создание новой братчины.
        await db.execute("DELETE FROM clan_members WHERE vk_id = ?", (leader_vk_id,))
        cur = await db.execute(
            "INSERT INTO clans (name, leader_vk_id) VALUES (?, ?)",
            (name, leader_vk_id),
        )
        await db.execute(
            "INSERT INTO clan_members (vk_id, clan_id, role) VALUES (?, ?, 'leader')",
            (leader_vk_id, cur.lastrowid),
        )
        await db.commit()
        return cur.lastrowid


async def get_clan_by_name(name: str):
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM clans WHERE name = ?", (name,))
        return await cur.fetchone()


async def rename_clan(clan_id: int, name: str) -> None:
    """Переименование братчины (глава)."""
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("UPDATE clans SET name = ? WHERE id = ?", (name, clan_id))
        await db.commit()


async def get_clan(clan_id: int):
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM clans WHERE id = ?", (clan_id,))
        return await cur.fetchone()


async def get_member_clan(vk_id: int):
    """Клан игрока или None."""
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT c.*, m.role AS member_role FROM clans c JOIN clan_members m ON m.clan_id = c.id"
            " WHERE m.vk_id = ?",
            (vk_id,),
        )
        return await cur.fetchone()


async def set_clan_role(vk_id: int, role: str) -> bool:
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "UPDATE clan_members SET role = ? WHERE vk_id = ?", (role, vk_id)
        )
        await db.commit()
        return cur.rowcount > 0


async def get_clan_role(vk_id: int) -> str:
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("SELECT role FROM clan_members WHERE vk_id = ?", (vk_id,))
        row = await cur.fetchone()
        return row[0] if row else "member"


async def log_raid(vk_id: int, target_vk_id: int, x: int, y: int) -> None:
    """Запись о грабеже для дневного лимита (марши после боя удаляются)."""
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT INTO raid_log (vk_id, target_vk_id, x, y, ts) VALUES (?, ?, ?, ?, ?)",
            (vk_id, target_vk_id, x, y, int(time.time())),
        )
        await db.execute("DELETE FROM raid_log WHERE ts < ?", (int(time.time()) - 3 * 86400,))
        await db.commit()


async def count_recent_raids(vk_id: int, x: int, y: int, within_sec: int) -> int:
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "SELECT COUNT(*) FROM raid_log WHERE vk_id = ? AND x = ? AND y = ? AND ts >= ?",
            (vk_id, x, y, int(time.time()) - within_sec),
        )
        return (await cur.fetchone())[0]


async def count_recent_wataga_raids(vk_id: int, within_sec: int) -> int:
    """Набеги ватаг по игроку за окно (для дневного лимита): raid_log с target_vk_id = 0."""
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "SELECT COUNT(*) FROM raid_log WHERE vk_id = ? AND target_vk_id = 0 AND ts >= ?",
            (vk_id, int(time.time()) - within_sec),
        )
        return (await cur.fetchone())[0]


async def add_population_debt(vk_id: int, delta: int) -> None:
    """Угнанные/потерянные жители: возвращаются постепенно (см. game/tick.py)."""
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "UPDATE players SET population_debt = MAX(0, population_debt + ?) WHERE vk_id = ?",
            (delta, vk_id),
        )
        await db.commit()


async def join_clan(vk_id: int, clan_id: int) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT OR REPLACE INTO clan_members (vk_id, clan_id) VALUES (?, ?)",
            (vk_id, clan_id),
        )
        await db.commit()


async def leave_clan(vk_id: int) -> int | None:
    """Выход из клана. Возвращает clan_id или None."""
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "SELECT clan_id FROM clan_members WHERE vk_id = ?", (vk_id,)
        )
        row = await cur.fetchone()
        if row is None:
            return None
        await db.execute("DELETE FROM clan_members WHERE vk_id = ?", (vk_id,))
        await db.commit()
        return row[0]


# --- Приглашения и заявки в братчину (clan_pending) ---
# kind: 'invite' — глава пригласил игрока; 'apply' — игрок подал заявку.


async def add_clan_pending(clan_id: int, vk_id: int, kind: str) -> bool:
    """Создать приглашение/заявку. False, если такая уже есть."""
    async with aiosqlite.connect(DB_PATH) as db:
        try:
            await db.execute(
                "INSERT INTO clan_pending (clan_id, vk_id, kind, created_at) VALUES (?, ?, ?, ?)",
                (clan_id, vk_id, kind, int(time.time())),
            )
            await db.commit()
            return True
        except Exception:
            return False


async def get_clan_pending(clan_id: int, kind: str) -> list:
    """Ожидающие заявки/приглашения братчины (новые первыми)."""
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT * FROM clan_pending WHERE clan_id = ? AND kind = ? ORDER BY id",
            (clan_id, kind),
        )
        return [dict(r) for r in await cur.fetchall()]


async def get_pending_for_player(vk_id: int, kind: str) -> list:
    """Приглашения/заявки игрока (новые первыми)."""
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT * FROM clan_pending WHERE vk_id = ? AND kind = ? ORDER BY id DESC",
            (vk_id, kind),
        )
        return [dict(r) for r in await cur.fetchall()]


async def remove_clan_pending(pending_id: int) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("DELETE FROM clan_pending WHERE id = ?", (pending_id,))
        await db.commit()


async def cleanup_old_pending(now: int, max_age_sec: int = 3 * 86400) -> int:
    """Чистит протухшие приглашения/заявки старше max_age_sec."""
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "DELETE FROM clan_pending WHERE created_at < ?", (now - max_age_sec,)
        )
        await db.commit()
        return cur.rowcount or 0


# --- События и караваны ---


async def ensure_event_row(vk_id: int, next_at: int) -> None:
    """Первая запись расписания событий для игрока."""
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT OR IGNORE INTO event_log (vk_id, next_at) VALUES (?, ?)",
            (vk_id, next_at),
        )
        await db.commit()


async def get_event_candidates(now: int) -> list:
    """Игроки, которым пора выдать случайное событие."""
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("SELECT vk_id FROM event_log WHERE next_at <= ?", (now,))
        return [r[0] for r in await cur.fetchall()]


async def reschedule_event(vk_id: int, next_at: int) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT INTO event_log (vk_id, next_at) VALUES (?, ?)"
            " ON CONFLICT(vk_id) DO UPDATE SET next_at = excluded.next_at",
            (vk_id, next_at),
        )
        await db.commit()


async def spawn_caravan(vk_id: int, expires_at: int, loot: dict, guards: int) -> None:
    """Купеческий караван у ворот: ждёт решения, пока не уйдёт."""
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT OR REPLACE INTO caravan_raids (vk_id, expires_at, loot_json, guards)"
            " VALUES (?, ?, ?, ?)",
            (vk_id, expires_at, json.dumps(loot, ensure_ascii=False), guards),
        )
        await db.commit()


async def get_caravan(vk_id: int):
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM caravan_raids WHERE vk_id = ?", (vk_id,))
        return await cur.fetchone()


async def remove_caravan(vk_id: int) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("DELETE FROM caravan_raids WHERE vk_id = ?", (vk_id,))
        await db.commit()


async def cleanup_expired_caravans(now: int) -> int:
    """Караваны, не разграбленные в срок, уходят мимо."""
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("DELETE FROM caravan_raids WHERE expires_at < ?", (now,))
        await db.commit()
        return cur.rowcount or 0


# --- События с выбором игрока ---


async def set_pending_event(vk_id: int, kind: str, expires_at: int, data: dict) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT OR REPLACE INTO event_pending (vk_id, kind, expires_at, data_json)"
            " VALUES (?, ?, ?, ?)",
            (vk_id, kind, expires_at, json.dumps(data, ensure_ascii=False)),
        )
        await db.commit()


async def get_pending_event(vk_id: int):
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM event_pending WHERE vk_id = ?", (vk_id,))
        return await cur.fetchone()


async def remove_pending_event(vk_id: int) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("DELETE FROM event_pending WHERE vk_id = ?", (vk_id,))
        await db.commit()


async def cleanup_expired_pending_events(now: int) -> int:
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("DELETE FROM event_pending WHERE expires_at < ?", (now,))
        await db.commit()
        return cur.rowcount or 0


async def reset_player(vk_id: int) -> None:
    """Полный сброс прогресса игрока (для «начать заново»):
    стирает реальный аккаунт и все его данные.
    Клан главы распускается, иначе — выход из братчины."""
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "SELECT clan_id FROM clan_members WHERE vk_id = ?", (vk_id,))
        mem = await cur.fetchone()
        if mem:
            clan_id = mem[0]
            cur = await db.execute(
                "SELECT leader_vk_id FROM clans WHERE id = ?", (clan_id,))
            owner = await cur.fetchone()
            if owner and owner[0] == vk_id:
                await db.execute("DELETE FROM clans WHERE id = ?", (clan_id,))
                await db.execute(
                    "DELETE FROM clan_members WHERE clan_id = ?", (clan_id,))
                await db.execute(
                    "DELETE FROM clan_diplomacy WHERE clan_a = ? OR clan_b = ?",
                    (clan_id, clan_id))
                await db.execute(
                    "DELETE FROM rallies WHERE clan_id = ?", (clan_id,))
            else:
                await db.execute(
                    "DELETE FROM clan_members WHERE vk_id = ?", (vk_id,))
        for t in ("players", "buildings", "armies", "trainings", "sciences",
                  "researches", "expeditions", "artefacts", "estates", "scouts",
                  "marches", "buffs", "achievements", "notifications",
                  "patrols", "discoveries", "spies"):
            await db.execute("DELETE FROM {} WHERE vk_id = ?".format(t), (vk_id,))
        await db.execute("DELETE FROM transfers WHERE vk_from = ?", (vk_id,))
        await db.execute("DELETE FROM garrisons WHERE owner_vk_id = ?", (vk_id,))
        await db.execute("DELETE FROM market_orders WHERE seller_vk_id = ?", (vk_id,))
        await db.execute("DELETE FROM raids WHERE vk_id = ?", (vk_id,))
        await db.execute("DELETE FROM raid_log WHERE vk_id = ?", (vk_id,))
        await db.execute("DELETE FROM rallies WHERE initiator_vk_id = ?", (vk_id,))
        await db.commit()


async def clan_member_ids(clan_id: int) -> list:
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "SELECT vk_id FROM clan_members WHERE clan_id = ?", (clan_id,)
        )
        return [r[0] for r in await cur.fetchall()]


async def clan_members_info(clan_id: int) -> list:
    """Участники братчины: [{vk_id, name, city_name, role}] (глава первым)."""
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT m.vk_id, m.role, p.name, p.city_name FROM clan_members m"
            " JOIN players p ON p.vk_id = m.vk_id WHERE m.clan_id = ?"
            " ORDER BY CASE m.role WHEN 'leader' THEN 0 WHEN 'officer' THEN 1 ELSE 2 END, m.vk_id",
            (clan_id,),
        )
        return [dict(r) for r in await cur.fetchall()]


async def count_orphan_memberships(vk_id: int) -> int:
    """Сколько у родственника битых членств: ряды в clan_members, где клан
    (на который они ссылаются) уже удалён. Такие ряды роняли создание братчины
    из-за UNIQUE constraint failed: clan_members.vk_id."""
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "SELECT COUNT(*) FROM clan_members m"
            " WHERE m.vk_id = ? AND NOT EXISTS (SELECT 1 FROM clans c WHERE c.id = m.clan_id)",
            (vk_id,),
        )
        row = await cur.fetchone()
        return int(row[0]) if row else 0


async def cleanup_orphan_memberships(vk_id: int) -> int:
    """Удалить все битые членства игрока (сослаться на несуществующий клан).
    Возвращает число удалённых рядов."""
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "DELETE FROM clan_members WHERE vk_id = ?"
            " AND NOT EXISTS (SELECT 1 FROM clans c WHERE c.id = clan_members.clan_id)",
            (vk_id,),
        )
        await db.commit()
        return cur.rowcount or 0


async def cleanup_all_orphan_memberships() -> int:
    """Глобальная очистка осиротевших членств по всей БД (ряды из clan_members,
    ссылающиеся на несуществующий клан). Вызывается при старте бота, чтобы битые
    записи не накапливались и не роняли создание/вступление в братчину."""
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "DELETE FROM clan_members"
            " WHERE NOT EXISTS (SELECT 1 FROM clans c WHERE c.id = clan_members.clan_id)"
        )
        await db.commit()
        return cur.rowcount or 0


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


async def donate_to_clan(vk_id: int, clan_id: int, res: dict) -> bool:
    player = await get_player(vk_id)
    if not all(player[r] >= v for r, v in res.items()):
        return False
    if not await spend_resources(vk_id, res):
        return False
    sets = ", ".join(f"{r} = {r} + ?" for r in res)
    params = [*res.values(), clan_id]
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(f"UPDATE clans SET {sets} WHERE id = ?", params)
        await db.commit()
    return True


async def clan_payout(clan_id: int, vk_id: int, res: dict) -> bool:
    """Выдаёт ресурсы из казны участнику. Возвращает False, если не хватает."""
    clan = await get_clan(clan_id)
    if not clan or not all((clan[r] or 0) >= v for r, v in res.items()):
        return False
    sets = ", ".join(f"{r} = {r} - ?" for r in res)
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(f"UPDATE clans SET {sets} WHERE id = ?", [*res.values(), clan_id])
        await db.commit()
    await apply_loot(vk_id, res)
    return True


async def clan_spend_silver(clan_id: int, amount: int) -> bool:
    """Списывает серебро из казны (свитки для всей братчины)."""
    clan = await get_clan(clan_id)
    if not clan or (clan["silver"] or 0) < amount:
        return False
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("UPDATE clans SET silver = silver - ? WHERE id = ?", (amount, clan_id))
        await db.commit()
    return True


async def log_treasury(clan_id: int, kind: str, vk_id: int | None = None,
                       target_vk_id: int | None = None, resource: str | None = None,
                       amount: int | None = None, note: str | None = None) -> None:
    """Запись в журнал казны: donate/payout/scroll/tithe."""
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT INTO clan_treasury_log (clan_id, ts, kind, vk_id, target_vk_id, resource, amount, note)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (clan_id, int(time.time()), kind, vk_id, target_vk_id, resource, amount, note),
        )
        await db.commit()


async def get_treasury_log(clan_id: int, limit: int = 30) -> list:
    """Последние операции казны с именами участников, новые первыми."""
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT l.*, p1.name AS actor_name, p2.name AS target_name"
            " FROM clan_treasury_log l"
            " LEFT JOIN players p1 ON p1.vk_id = l.vk_id"
            " LEFT JOIN players p2 ON p2.vk_id = l.target_vk_id"
            " WHERE l.clan_id = ? ORDER BY l.id DESC LIMIT ?",
            (clan_id, limit),
        )
        return [dict(r) for r in await cur.fetchall()]


async def disband_clan(clan_id: int) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("DELETE FROM clan_members WHERE clan_id = ?", (clan_id,))
        await db.execute("DELETE FROM clan_diplomacy WHERE clan_a = ? OR clan_b = ?", (clan_id, clan_id))
        await db.execute("DELETE FROM clans WHERE id = ?", (clan_id,))
        await db.commit()


# --- Дипломатия братчин ---


def _diplo_pair(a: int, b: int) -> tuple:
    return (min(int(a), int(b)), max(int(a), int(b)))


async def get_clan_by_name_ci(name: str):
    """Поиск братчины без учёта регистра (SQLite LOWER не умеет кириллицу)."""
    name = (name or "").strip().lower()
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM clans")
        rows = await cur.fetchall()
    for r in rows:
        if (r["name"] or "").lower() == name:
            return r
    return None


async def get_diplomacy(clan_a: int, clan_b: int):
    """Отношения между братчинами: строка с kind или None."""
    a, b = _diplo_pair(clan_a, clan_b)
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT * FROM clan_diplomacy WHERE clan_a = ? AND clan_b = ?", (a, b))
        row = await cur.fetchone()
        return dict(row) if row else None


async def set_diplomacy(clan_a: int, clan_b: int, kind: str, requested_by: int = 0) -> None:
    """Записывает отношения (alliance_request/alliance/war); война снимает союз."""
    a, b = _diplo_pair(clan_a, clan_b)
    if kind == "war":
        async with aiosqlite.connect(DB_PATH) as db:
            await db.execute(
                "DELETE FROM clan_diplomacy WHERE clan_a = ? AND clan_b = ?", (a, b))
            await db.commit()
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT OR REPLACE INTO clan_diplomacy (clan_a, clan_b, kind, requested_by, created_at)"
            " VALUES (?, ?, ?, ?, ?)",
            (a, b, kind, requested_by, int(time.time())))
        await db.commit()


async def remove_diplomacy(clan_a: int, clan_b: int) -> None:
    a, b = _diplo_pair(clan_a, clan_b)
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "DELETE FROM clan_diplomacy WHERE clan_a = ? AND clan_b = ?", (a, b))
        await db.commit()


async def diplomacy_list(clan_id: int) -> list:
    """Связи братчины: [{other_id, name, kind, requested_by}] (войны и союзы первыми)."""
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT d.kind, d.requested_by, c.id AS other_id, c.name"
            " FROM clan_diplomacy d JOIN clans c ON c.id = CASE"
            " WHEN d.clan_a = ? THEN d.clan_b ELSE d.clan_a END"
            " WHERE d.clan_a = ? OR d.clan_b = ?"
            " ORDER BY CASE d.kind WHEN 'war' THEN 0 WHEN 'alliance' THEN 1 ELSE 2 END, c.name",
            (clan_id, clan_id, clan_id))
        return [dict(r) for r in await cur.fetchall()]


async def get_buff_until(vk_id: int, code: str) -> int | None:
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "SELECT until FROM buffs WHERE vk_id = ? AND code = ?", (vk_id, code)
        )
        row = await cur.fetchone()
        return row[0] if row else None


async def set_buff(vk_id: int, code: str, until: int) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT INTO buffs (vk_id, code, until) VALUES (?, ?, ?)"
            " ON CONFLICT(vk_id, code) DO UPDATE SET until = ?",
            (vk_id, code, until, until),
        )
        await db.commit()


async def get_active_buffs(vk_id: int) -> dict:
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "SELECT code, until FROM buffs WHERE vk_id = ? AND until > ?",
            (vk_id, int(time.time())),
        )
        return {r[0]: r[1] for r in await cur.fetchall()}


async def add_win(vk_id: int) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "UPDATE players SET wins = wins + 1 WHERE vk_id = ?", (vk_id,)
        )
        await db.commit()


DAILY_REWARDS = [
    {"wood": 200, "stone": 150},
    {"grain": 250},
    {"gold": 150},
    {"iron": 120},
    {"gold": 250, "grain": 150},
    {"stone": 300, "wood": 300},
    {"silver": 1},
]


async def claim_daily(vk_id: int) -> tuple | None:
    """Ежедневная награда. Возвращает (streak, reward) или None, если уже получено."""
    from datetime import date, timedelta

    player = await get_player(vk_id)
    if player is None:
        return None
    today = date.today().isoformat()
    if player["last_daily"] == today:
        return None
    yesterday = (date.today() - timedelta(days=1)).isoformat()
    streak = (player["daily_streak"] or 0) + 1 if player["last_daily"] == yesterday else 1
    reward = DAILY_REWARDS[(streak - 1) % len(DAILY_REWARDS)]
    await apply_loot(vk_id, reward)
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "UPDATE players SET last_daily = ?, daily_streak = ? WHERE vk_id = ?",
            (today, streak, vk_id),
        )
        await db.commit()
    return streak, reward


async def grant_achievement(vk_id: int, code: str) -> bool:
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "INSERT OR IGNORE INTO achievements (vk_id, code) VALUES (?, ?)",
            (vk_id, code),
        )
        await db.commit()
        return cur.rowcount > 0


async def get_achievements(vk_id: int) -> set:
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "SELECT code FROM achievements WHERE vk_id = ?", (vk_id,)
        )
        return {r[0] for r in await cur.fetchall()}


async def grant_banner(vk_id: int, code: str) -> bool:
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "INSERT OR IGNORE INTO banners (vk_id, code) VALUES (?, ?)",
            (vk_id, code),
        )
        await db.commit()
        return cur.rowcount > 0


async def get_banners(vk_id: int) -> set:
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "SELECT code FROM banners WHERE vk_id = ?", (vk_id,)
        )
        return {r[0] for r in await cur.fetchall()}


async def get_arch_kurgan_state() -> Optional[dict]:
    """Получить состояние Архикургана из БД."""
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "SELECT state FROM arch_kurgan_state WHERE id = 1"
        )
        row = await cur.fetchone()
        if row:
            data = json.loads(row[0])
            # JSON не умеет множества: hit_cities_this_wave приходит списком.
            if isinstance(data.get("hit_cities_this_wave"), list):
                data["hit_cities_this_wave"] = set(data["hit_cities_this_wave"])
            return data
        return None


async def set_arch_kurgan_state(state: dict) -> None:
    """Сохранить состояние Архикургана в БД."""
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "CREATE TABLE IF NOT EXISTS arch_kurgan_state (id INTEGER PRIMARY KEY, state TEXT NOT NULL)"
        )
        await db.execute(
            "INSERT OR REPLACE INTO arch_kurgan_state (id, state) VALUES (1, ?)",
            (json.dumps(state, ensure_ascii=False, default=list),),
        )
        await db.commit()


async def add_garrison(owner_vk_id: int, x: int, y: int, army: dict) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT INTO garrisons (owner_vk_id, x, y, army_json) VALUES (?, ?, ?, ?)",
            (owner_vk_id, x, y, json.dumps(army)),
        )
        await db.commit()


async def delete_garrisons_at(x: int, y: int) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("DELETE FROM garrisons WHERE x = ? AND y = ?", (x, y))
        await db.commit()


async def get_garrisons_at(x: int, y: int) -> list:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT * FROM garrisons WHERE x = ? AND y = ?", (x, y)
        )
        return [
            {**dict(r), "army": json.loads(r["army_json"])}
            for r in await cur.fetchall()
        ]


async def get_own_garrisons(vk_id: int) -> list:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT * FROM garrisons WHERE owner_vk_id = ?", (vk_id,)
        )
        return [
            {**dict(r), "army": json.loads(r["army_json"])}
            for r in await cur.fetchall()
        ]


async def delete_garrison(garrison_id: int) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("DELETE FROM garrisons WHERE id = ?", (garrison_id,))
        await db.commit()


async def update_garrison_army(garrison_id: int, army: dict) -> None:
    """Перезаписывает состав гарнизона (после потерь в бою)."""
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "UPDATE garrisons SET army_json = ? WHERE id = ?",
            (json.dumps(army), garrison_id),
        )
        await db.commit()


async def damage_random_buildings(vk_id: int, count: int, priority: list[str] | None = None) -> list:
    """Снижает уровень до N зданий на 1; Городище недоступно для разрушения."""
    damaged = []
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT code FROM buildings WHERE vk_id = ? AND code != 'gorodishe' AND level > 0",
            (vk_id,),
        )
        rows = await cur.fetchall()
        random.shuffle(rows)
        if priority:
            order = {code: i for i, code in enumerate(priority)}
            rows.sort(key=lambda row: order.get(row["code"], len(order)))
        for r in rows[:count]:
            await db.execute(
                "UPDATE buildings SET level = level - 1 WHERE vk_id = ? AND code = ?",
                (vk_id, r["code"]),
            )
            damaged.append(r["code"])
        await db.commit()
    return damaged


async def expire_estates(now: int) -> list:
    """Удаляет истёкшие владения и возвращает гарнизоны их владельцам."""
    expired = []
    async with aiosqlite.connect(DB_PATH) as conn:
        conn.row_factory = aiosqlite.Row
        cur = await conn.execute("SELECT * FROM estates WHERE expires_at IS NOT NULL AND expires_at <= ?", (now,))
        rows = await cur.fetchall()
        for row in rows:
            gcur = await conn.execute("SELECT * FROM garrisons WHERE x = ? AND y = ?", (row["x"], row["y"]))
            garrisons = await gcur.fetchall()
            for g in garrisons:
                expired.append({"vk_id": g["owner_vk_id"], "army": json.loads(g["army_json"]), "x": row["x"], "y": row["y"]})
                await conn.execute("DELETE FROM garrisons WHERE id = ?", (g["id"],))
            await conn.execute("DELETE FROM estates WHERE id = ?", (row["id"],))
        await conn.commit()
    return expired


async def start_spy_mission(vk_id: int, x: int, y: int, ready_at: int) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT INTO spies (vk_id, x, y, ready_at) VALUES (?, ?, ?, ?)"
            " ON CONFLICT(vk_id) DO UPDATE SET x = ?, y = ?, ready_at = ?",
            (vk_id, x, y, ready_at, x, y, ready_at),
        )
        await db.commit()


async def get_spy_mission(vk_id: int):
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM spies WHERE vk_id = ?", (vk_id,))
        row = await cur.fetchone()
        return dict(row) if row else None


async def finish_spy_missions_due(now: int) -> list:
    out = []
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM spies WHERE ready_at <= ?", (now,))
        rows = await cur.fetchall()
        for r in rows:
            await db.execute("DELETE FROM spies WHERE vk_id = ?", (r["vk_id"],))
            out.append((r["vk_id"], r["x"], r["y"]))
        await db.commit()
    return out


async def create_rally(clan_id: int, initiator_vk_id: int, x: int, y: int,
                       arrive_at: int, army: dict) -> None:
    contribs = [{"vk": initiator_vk_id, "army": army}]
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT INTO rallies (clan_id, x, y, initiator_vk_id, arrive_at, contributions_json)"
            " VALUES (?, ?, ?, ?, ?, ?)"
            " ON CONFLICT(clan_id) DO UPDATE SET"
            " x = ?, y = ?, initiator_vk_id = ?, arrive_at = ?, contributions_json = ?",
            (clan_id, x, y, initiator_vk_id, arrive_at, json.dumps(contribs),
             x, y, initiator_vk_id, arrive_at, json.dumps(contribs)),
        )
        await db.commit()


async def join_rally(clan_id: int, vk_id: int, army: dict) -> bool:
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "SELECT contributions_json FROM rallies WHERE clan_id = ?", (clan_id,)
        )
        row = await cur.fetchone()
        if row is None:
            return False
        contribs = json.loads(row[0])
        for c in contribs:
            if c["vk"] == vk_id:
                return False
        contribs.append({"vk": vk_id, "army": army})
        await db.execute(
            "UPDATE rallies SET contributions_json = ? WHERE clan_id = ?",
            (json.dumps(contribs), clan_id),
        )
        await db.commit()
        return True


async def get_rally(clan_id: int):
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM rallies WHERE clan_id = ?", (clan_id,))
        row = await cur.fetchone()
        if row is None:
            return None
        row = dict(row)
        row["initiator"] = row["initiator_vk_id"]
        row["contributions"] = json.loads(row.pop("contributions_json"))
        return row


async def pop_due_rallies(now: int) -> list:
    out = []
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM rallies WHERE arrive_at <= ?", (now,))
        rows = await cur.fetchall()
        for r in rows:
            await db.execute("DELETE FROM rallies WHERE clan_id = ?", (r["clan_id"],))
            out.append({
                "clan_id": r["clan_id"],
                "x": r["x"],
                "y": r["y"],
                "initiator": r["initiator_vk_id"],
                "contributions": json.loads(r["contributions_json"]),
            })
        await db.commit()
    return out


async def cancel_rally_refund(clan_id: int) -> bool:
    rally = await get_rally(clan_id)
    if rally is None:
        return False
    for c in rally["contributions"]:
        for slot, cnt in c["army"].items():
            await add_army(c["vk"], slot, cnt)
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("DELETE FROM rallies WHERE clan_id = ?", (clan_id,))
        await db.commit()
    return True


async def create_arch_rally(clan_id: int, initiator_vk_id: int, arrive_at: int, army: dict) -> None:
    contribs = [{"vk": initiator_vk_id, "army": army}]
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT INTO arch_rallies (clan_id, initiator_vk_id, arrive_at, contributions_json)"
            " VALUES (?, ?, ?, ?)"
            " ON CONFLICT(clan_id) DO UPDATE SET"
            " initiator_vk_id = ?, arrive_at = ?, contributions_json = ?",
            (clan_id, initiator_vk_id, arrive_at, json.dumps(contribs),
             initiator_vk_id, arrive_at, json.dumps(contribs)),
        )
        await db.commit()


async def join_arch_rally(clan_id: int, vk_id: int, army: dict) -> bool:
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "SELECT contributions_json FROM arch_rallies WHERE clan_id = ?", (clan_id,)
        )
        row = await cur.fetchone()
        if row is None:
            return False
        contribs = json.loads(row[0])
        for c in contribs:
            if c["vk"] == vk_id:
                return False
        contribs.append({"vk": vk_id, "army": army})
        await db.execute(
            "UPDATE arch_rallies SET contributions_json = ? WHERE clan_id = ?",
            (json.dumps(contribs), clan_id),
        )
        await db.commit()
        return True


async def get_arch_rally(clan_id: int):
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM arch_rallies WHERE clan_id = ?", (clan_id,))
        row = await cur.fetchone()
        if row is None:
            return None
        row = dict(row)
        row["initiator"] = row["initiator_vk_id"]
        row["contributions"] = json.loads(row.pop("contributions_json"))
        return row


async def cancel_arch_rally_refund(clan_id: int) -> bool:
    rally = await get_arch_rally(clan_id)
    if rally is None:
        return False
    for c in rally["contributions"]:
        for slot, cnt in c["army"].items():
            await add_army(c["vk"], slot, cnt)
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("DELETE FROM arch_rallies WHERE clan_id = ?", (clan_id,))
        await db.commit()
    return True


async def pop_due_arch_rallies(now: int) -> list:
    out = []
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM arch_rallies WHERE arrive_at <= ?", (now,))
        rows = await cur.fetchall()
        for r in rows:
            await db.execute("DELETE FROM arch_rallies WHERE clan_id = ?", (r["clan_id"],))
            out.append({
                "clan_id": r["clan_id"],
                "initiator": r["initiator_vk_id"],
                "contributions": json.loads(r["contributions_json"]),
            })
        await db.commit()
    return out


async def start_patrol(vk_id: int, x: int, y: int, ready_at: int) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT INTO patrols (vk_id, x, y, ready_at) VALUES (?, ?, ?, ?)"
            " ON CONFLICT(vk_id) DO UPDATE SET x = ?, y = ?, ready_at = ?",
            (vk_id, x, y, ready_at, x, y, ready_at),
        )
        await db.commit()


async def get_patrol(vk_id: int):
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM patrols WHERE vk_id = ?", (vk_id,))
        row = await cur.fetchone()
        return dict(row) if row else None


async def finish_patrols_due(now: int) -> list:
    out = []
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM patrols WHERE ready_at <= ?", (now,))
        rows = await cur.fetchall()
        for r in rows:
            await db.execute("DELETE FROM patrols WHERE vk_id = ?", (r["vk_id"],))
            # Патруль — это тоже разведка: засчитываем её в поручение
            # «Проведи первую разведку» (как и полноценные разведки).
            await db.execute(
                "UPDATE players SET scouts_done = scouts_done + 1 WHERE vk_id = ?",
                (r["vk_id"],),
            )
            out.append((r["vk_id"], r["x"], r["y"]))
        await db.commit()
    return out


async def add_discovery(vk_id: int, x: int, y: int, tier: int) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT INTO discoveries (vk_id, x, y, tier) VALUES (?, ?, ?, ?)",
            (vk_id, x, y, tier),
        )
        await db.commit()


async def get_discoveries(vk_id: int) -> list:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT * FROM discoveries WHERE vk_id = ? ORDER BY id", (vk_id,)
        )
        return [dict(r) for r in await cur.fetchall()]


async def delete_discovery(discovery_id: int) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("DELETE FROM discoveries WHERE id = ?", (discovery_id,))
        await db.commit()


async def trim_discoveries(vk_id: int, max_count: int) -> int:
    """Удаляет самые старые разведанные курганы сверх лимита.
    Возвращает число удалённых."""
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "SELECT id FROM discoveries WHERE vk_id = ? ORDER BY id", (vk_id,))
        ids = [row[0] for row in await cur.fetchall()]
        if len(ids) <= max_count:
            return 0
        stale = ids[:-max_count]
        for did in stale:
            await db.execute("DELETE FROM discoveries WHERE id = ?", (did,))
        await db.commit()
        return len(stale)


async def add_science_points(vk_id: int, delta: float) -> None:
    # Держим полную точность: round(..., 1) обнулял набегающие за короткие
    # тики доли очка, и наука у активных игроков "стояла на месте".
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "UPDATE players SET science_points = science_points + ? WHERE vk_id = ?",
            (delta, vk_id),
        )
        await db.commit()


async def spend_science_points(vk_id: int, amount: int) -> bool:
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "UPDATE players SET science_points = science_points - ?"
            " WHERE vk_id = ? AND science_points >= ?",
            (amount, vk_id, amount),
        )
        await db.commit()
        return cur.rowcount > 0


async def apply_loot(vk_id: int, loot: dict) -> None:
    """Добавляет добычу с учётом вместимости амбаров (серебро — без лимита)."""
    from game.buildings import storage_cap

    player = await get_player(vk_id)
    levels = await get_levels(vk_id)
    cap = storage_cap(levels.get("kleti", {}).get("level", 0))
    sets = []
    params = []
    for res_name, amount in loot.items():
        if res_name == "silver":
            sets.append("silver = silver + ?")
            params.append(amount)
        else:
            sets.append(f"{res_name} = min({res_name} + ?, ?)")
            params.extend([amount, cap])
    if not sets:
        return
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            f"UPDATE players SET {', '.join(sets)} WHERE vk_id = ?",
            [*params, vk_id],
        )
        await db.commit()


async def apply_robbery_loot(vk_id: int, loot: dict) -> dict:
    """Начисляет добычу игроку: 10% уходит в казну его братчины.

    Возвращает словарь того, что ушло в казну (пустой, если братчины нет
    или добычи не было). Налог снимается только с грабежа — рефанды,
    квесты и караваны идут через apply_loot без десятины.
    """
    if not loot:
        return {}
    clan = await get_member_clan(vk_id)
    if not clan:
        await apply_loot(vk_id, loot)
        return {}
    tithe = {}
    remainder = {}
    for r, v in loot.items():
        if r not in ("gold", "wood", "grain", "stone", "iron", "silver"):
            remainder[r] = v
            continue
        t = int(v) // 10
        tithe[r] = t if t > 0 else 0
        remainder[r] = v - tithe[r]
    if any(tithe.values()):
        tithe = {r: v for r, v in tithe.items() if v > 0}
        sets = ", ".join(f"{r} = {r} + ?" for r in tithe)
        async with aiosqlite.connect(DB_PATH) as db:
            await db.execute(
                f"UPDATE clans SET {sets} WHERE id = ?",
                [*tithe.values(), clan["id"]],
            )
            await db.commit()
        for r, v in tithe.items():
            await log_treasury(clan["id"], "tithe", vk_id, None, r, v)
    await apply_loot(vk_id, remainder)
    return tithe


async def add_gold(vk_id: int, amount: int) -> None:
    """Начисляет золото напрямую, без учёта вместимости амбаров."""
    if not amount:
        return
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "UPDATE players SET gold = gold + ? WHERE vk_id = ?", (amount, vk_id)
        )
        await db.commit()


async def deduct_resources(vk_id: int, costs: dict) -> None:
    if not costs:
        return
    sets = ", ".join(f"{res} = max({res} - ?, 0)" for res in costs)
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            f"UPDATE players SET {sets} WHERE vk_id = ?",
            [*costs.values(), vk_id],
        )
        await db.commit()
