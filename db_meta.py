# -*- coding: utf-8 -*-
"""
Баффы, витязи, ежедневки, достижения, баннеры и топы.

Вынесено из db_queries.py; db.py остаётся фасадом.
"""
import json
import time
from typing import Optional
import aiosqlite

from game.heroes import wound_seconds

from db_core import _session  # noqa: F401 — соединения живут в ядре

from db_common import get_sciences
from db_common import apply_loot
from db_common import get_players_ids
from db_notifications import add_notification


async def get_buff_until(vk_id: int, code: str) -> int | None:
    async with _session() as db:
        cur = await db.execute(
            "SELECT until FROM buffs WHERE vk_id = ? AND code = ?", (vk_id, code)
        )
        row = await cur.fetchone()
        return row[0] if row else None


async def set_buff(vk_id: int, code: str, until: int) -> None:
    async with _session() as db:
        await db.execute(
            "INSERT INTO buffs (vk_id, code, until) VALUES (?, ?, ?)"
            " ON CONFLICT(vk_id, code) DO UPDATE SET until = ?",
            (vk_id, code, until, until),
        )
        await db.commit()


async def buy_buff(vk_id: int, code: str, cost: int, hours: int, now: int,
                   max_hours: int | None = None) -> str:
    """Покупка свитка: «уже действует» (пора заканчивать срок), «полно», «poor» или «ok».

    Свиток можно брать впрок: каждый купленный срок добавляется к уже
    действующему, пока запас не дошёл до потолка (`max_hours` — неделя). Так
    игрок закупается на неделю вперёд, а не ждёт, пока баф истечёт.

    Проверка, списание серебра и выдача усиления — под одним замком
    (`BEGIN IMMEDIATE`): два нажатия разом не оплатят один срок дважды и не
    увели запас сверх потолка.
    """
    step = max(1, int(hours)) * 3600
    limit = int(max_hours) * 3600 if max_hours else None
    async with _session(isolation_level=None) as db:
        await db.execute("BEGIN IMMEDIATE")
        try:
            cur = await db.execute(
                "SELECT until FROM buffs WHERE vk_id = ? AND code = ?", (vk_id, code))
            row = await cur.fetchone()
            until = max(int(now), int(row[0])) if row is not None else int(now)
            if limit is not None and until + step > int(now) + limit:
                await db.execute("ROLLBACK")
                return "full"
            cur = await db.execute(
                "UPDATE players SET silver = silver - ? WHERE vk_id = ? AND silver >= ?",
                (int(cost), vk_id, int(cost)),
            )
            if cur.rowcount == 0:
                await db.execute("ROLLBACK")
                return "poor"
            await db.execute(
                "INSERT INTO buffs (vk_id, code, until) VALUES (?, ?, ?)"
                " ON CONFLICT(vk_id, code) DO UPDATE SET until = ?",
                (vk_id, code, until + step, until + step),
            )
            await db.execute("COMMIT")
        except Exception:
            await db.execute("ROLLBACK")
            raise
    return "ok"


async def buy_decree(vk_id: int, code: str, cost: int, hours: int, now: int,
                     max_hours: int | None = None) -> str:
    """Указ «Учёного двора» за очки науки: «ok», «busy», «full» или «poor».

    Разом держится не больше одного указа: пока один идёт, второй не берут
    («busy»). Тот же указ можно взять впрок — срок ложится к действующему,
    пока запас не дошёл до `max_hours` («full»). Очки уходят насовсем.

    Проверка, списание очков и выдача указа — под одним замком
    (`BEGIN IMMEDIATE`): два нажатия разом не оплатят один срок дважды и не
    заведут второй указ поверх первого. Очки списываются условием
    `science_points >= ?`, поэтому в минус они не уходят никогда.

    Код указа в таблице усилений — с префиксом (`game.decrees.buff_code`):
    свитки и указы живут в одной таблице, но не путаются.
    """
    from game.decrees import DECREE_PREFIX

    step = max(1, int(hours)) * 3600
    limit = int(max_hours) * 3600 if max_hours else None
    full_code = DECREE_PREFIX + code
    async with _session(isolation_level=None) as db:
        await db.execute("BEGIN IMMEDIATE")
        try:
            cur = await db.execute(
                "SELECT code, until FROM buffs WHERE vk_id = ? AND code LIKE ?",
                (vk_id, DECREE_PREFIX + "%"),
            )
            held = {str(r[0]): int(r[1]) for r in await cur.fetchall()
                    if int(r[1]) > int(now)}
            if any(c != full_code for c in held):
                await db.execute("ROLLBACK")
                return "busy"
            until = max(int(now), held.get(full_code, 0))
            if limit is not None and until + step > int(now) + limit:
                await db.execute("ROLLBACK")
                return "full"
            cur = await db.execute(
                "UPDATE players SET science_points = science_points - ?"
                " WHERE vk_id = ? AND science_points >= ?",
                (int(cost), vk_id, int(cost)),
            )
            if cur.rowcount == 0:
                await db.execute("ROLLBACK")
                return "poor"
            await db.execute(
                "INSERT INTO buffs (vk_id, code, until) VALUES (?, ?, ?)"
                " ON CONFLICT(vk_id, code) DO UPDATE SET until = ?",
                (vk_id, full_code, until + step, until + step),
            )
            await db.execute("COMMIT")
        except Exception:
            await db.execute("ROLLBACK")
            raise
    return "ok"


async def get_active_buffs(vk_id: int) -> dict:
    async with _session() as db:
        cur = await db.execute(
            "SELECT code, until FROM buffs WHERE vk_id = ? AND until > ?",
            (vk_id, int(time.time())),
        )
        return {r[0]: r[1] for r in await cur.fetchall()}


async def add_win(vk_id: int) -> None:
    async with _session() as db:
        await db.execute(
            "UPDATE players SET wins = wins + 1 WHERE vk_id = ?", (vk_id,)
        )
        await db.commit()


# ──────────────────────────── Витязи ────────────────────────────


async def get_heroes_by_ref(vk_id: int, busy_ref: str) -> list:
    """Витязи игрока, привязанные к конкретному походу/сбору/гарнизону."""
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT * FROM heroes WHERE vk_id = ? AND busy_ref = ?", (vk_id, busy_ref)
        )
        return [dict(r) for r in await cur.fetchall()]


async def get_heroes(vk_id: int) -> list:
    """Все витязи игрока: [{vk_id, code, state, busy_ref, wounded_until, dead}]."""
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT * FROM heroes WHERE vk_id = ? ORDER BY code", (vk_id,)
        )
        return [dict(r) for r in await cur.fetchall()]


async def get_hero(vk_id: int, code: str) -> dict | None:
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT * FROM heroes WHERE vk_id = ? AND code = ?", (vk_id, code)
        )
        row = await cur.fetchone()
        return dict(row) if row else None


async def unlock_hero(vk_id: int, code: str) -> bool:
    """Открывает витязя (INSERT OR IGNORE): один витязь на род на игрока."""
    async with _session() as db:
        cur = await db.execute(
            "INSERT OR IGNORE INTO heroes (vk_id, code) VALUES (?, ?)",
            (vk_id, code),
        )
        await db.commit()
        return cur.rowcount > 0


async def add_win_battles(vk_id: int, slots: list) -> None:
    """Начисляет победы по родам: {"melee": 3, "carrier": 1, ...}.

    Счётчики — JSON в строке игрока: два боя разом (игрок и бьёт, и обороняется)
    читали его вместе и теряли чужую запись. Теперь чтение и запись — под замком.
    """
    if not slots:
        return
    async with _session(isolation_level=None) as db:
        await db.execute("BEGIN IMMEDIATE")
        try:
            cur = await db.execute(
                "SELECT win_battles_json FROM players WHERE vk_id = ?", (vk_id,)
            )
            row = await cur.fetchone()
            data = json.loads(row[0]) if row and row[0] else {}
            for s in slots:
                data[s] = data.get(s, 0) + 1
            await db.execute(
                "UPDATE players SET win_battles_json = ? WHERE vk_id = ?",
                (json.dumps(data), vk_id),
            )
            await db.execute("COMMIT")
        except Exception:
            await db.execute("ROLLBACK")
            raise


async def get_win_battles(vk_id: int) -> dict:
    async with _session() as db:
        cur = await db.execute(
            "SELECT win_battles_json FROM players WHERE vk_id = ?", (vk_id,)
        )
        row = await cur.fetchone()
        return json.loads(row[0]) if row and row[0] else {}


async def add_hero_deeds(vk_id: int, keys: list) -> None:
    """Начисляет счётчики подвигов, которые не сводятся к победам.

    Например, "mercenary_strike" — каждый бой, где наёмники пошли в первую
    атаку, независимо от исхода: победа не нужна, важно, что водил.
    """
    if not keys:
        return
    async with _session(isolation_level=None) as db:
        await db.execute("BEGIN IMMEDIATE")
        try:
            cur = await db.execute(
                "SELECT hero_deeds_json FROM players WHERE vk_id = ?", (vk_id,)
            )
            row = await cur.fetchone()
            data = json.loads(row[0]) if row and row[0] else {}
            for k in keys:
                data[k] = data.get(k, 0) + 1
            await db.execute(
                "UPDATE players SET hero_deeds_json = ? WHERE vk_id = ?",
                (json.dumps(data), vk_id),
            )
            await db.execute("COMMIT")
        except Exception:
            await db.execute("ROLLBACK")
            raise


async def get_hero_deeds(vk_id: int) -> dict:
    """Счётчики подвигов игрока: {"mercenary_strike": 7, ...}."""
    async with _session() as db:
        cur = await db.execute(
            "SELECT hero_deeds_json FROM players WHERE vk_id = ?", (vk_id,)
        )
        row = await cur.fetchone()
        return json.loads(row[0]) if row and row[0] else {}


async def bind_heroes(vk_id: int, busy_ref: str, codes: list) -> None:
    """Привязывает витязей к походу/сбору/гарнизону: state=busy_ref.

    busy_ref вида "march:<id>", "rally:<clan_id>", "garrison:<id>".
    Витязь, уже занятый другим делом (state != 'home'), не перепривязывается.
    """
    if not codes:
        return
    async with _session() as db:
        placeholders = ",".join("?" for _ in codes)
        await db.execute(
            "UPDATE heroes SET state = ?, busy_ref = ? "
            "WHERE vk_id = ? AND code IN ({}) AND state = 'home'".format(placeholders),
            (busy_ref, busy_ref, vk_id, *codes),
        )
        await db.commit()


async def release_heroes_by_ref(vk_id: int, busy_ref: str) -> list:
    """Освобождает витязей по ссылке (поход/сбор/гарнизон разрешился).

    Возвращает коды освобождённых — для ранения при поражении.
    """
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT code FROM heroes WHERE vk_id = ? AND busy_ref = ?",
            (vk_id, busy_ref),
        )
        codes = [r["code"] for r in await cur.fetchall()]
        if codes:
            await db.execute(
                "UPDATE heroes SET state = 'home', busy_ref = NULL "
                "WHERE vk_id = ? AND busy_ref = ?",
                (vk_id, busy_ref),
            )
            await db.commit()
        return codes


async def release_heroes_stale() -> list:
    """Страховка от рассинхрона: витязи, чья ссылка уже не существует.

    Свипер зовёт раз в 5 минут; освобождает витязей, привязанных к
    походу/сбору/гарнизону, которых больше нет в БД (краш, сброс).
    Возвращает коды освобождённых (без ранения — исход боя неизвестен).
    """
    freed = []
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT * FROM heroes WHERE state != 'home' AND busy_ref IS NOT NULL"
        )
        for h in await cur.fetchall():
            ref = h["busy_ref"]
            kind, _, id_part = ref.partition(":")
            if kind == "march":
                exist = await db.execute("SELECT 1 FROM marches WHERE id = ?", (int(id_part),))
            elif kind == "garrison":
                exist = await db.execute("SELECT 1 FROM garrisons WHERE id = ?", (int(id_part),))
            elif kind == "rally":
                exist = await db.execute("SELECT 1 FROM rallies WHERE clan_id = ?", (int(id_part),))
            elif kind == "arch_rally":
                exist = await db.execute("SELECT 1 FROM arch_rallies WHERE clan_id = ?", (int(id_part),))
            else:
                continue
            if not await exist.fetchone():
                await db.execute(
                    "UPDATE heroes SET state = 'home', busy_ref = NULL WHERE vk_id = ? AND code = ?",
                    (h["vk_id"], h["code"]),
                )
                freed.append(h["code"])
        await db.commit()
    return freed


async def wound_heroes(vk_id: int, codes: list) -> list:
    """Ранит витязей на 8 часов; раненого повторно — насмерть.

    Возвращает коды павших (для уведомления). Возврат None не используется.
    Срок ранения сокращает «Витяжий устав» — тот же помощник, что читает
    карточка витязя и выкуп.
    """
    if not codes:
        return []
    now = int(time.time())
    wound_for = wound_seconds(await get_sciences(vk_id))
    dead = []
    async with _session() as db:
        for code in codes:
            cur = await db.execute(
                "SELECT wounded_until, dead FROM heroes WHERE vk_id = ? AND code = ?",
                (vk_id, code),
            )
            row = await cur.fetchone()
            if not row:
                continue
            wounded_until, dead_flag = row
            if dead_flag:
                continue
            if wounded_until and wounded_until > now:
                await db.execute(
                    "UPDATE heroes SET dead = 1, state = 'home', busy_ref = NULL "
                    "WHERE vk_id = ? AND code = ?",
                    (vk_id, code),
                )
                dead.append(code)
            else:
                await db.execute(
                    "UPDATE heroes SET wounded_until = ? WHERE vk_id = ? AND code = ?",
                    (now + wound_for, vk_id, code),
                )
        await db.commit()
    return dead


async def heal_heroes_by_win(vk_id: int, codes: list) -> list:
    """Победа с родом витязя сокращает лечение вдвое."""
    if not codes:
        return []
    healed = []
    now = int(time.time())
    async with _session() as db:
        for code in codes:
            cur = await db.execute(
                "SELECT wounded_until FROM heroes WHERE vk_id = ? AND code = ?",
                (vk_id, code),
            )
            row = await cur.fetchone()
            if not row or not row[0]:
                continue
            left = row[0] - now
            if left > 0:
                new_until = now + max(0, left // 2)
                await db.execute(
                    "UPDATE heroes SET wounded_until = ? WHERE vk_id = ? AND code = ?",
                    (new_until, vk_id, code),
                )
                healed.append(code)
        await db.commit()
    return healed


async def ransom_hero(vk_id: int, code: str, cost: int) -> str:
    """Выкуп павшего витязя одной заявкой: сперва сам витязь, потом серебро.

    Результат: ``ok``, ``alive`` (витязь и так в строю), ``missing`` (нет такого
    витязя), ``poor`` (серебра не хватает — витязь остаётся павшим).

    Раньше серебро списывалось до того, как смотрели, пал ли витязь: второе
    нажатие «выкупить» платило за уже выкупленного витязя второй раз. Теперь
    павшего забирает `UPDATE … WHERE dead = 1 RETURNING`, а проигравший гонку
    не платит: его заявка откатывается вместе со списанием.
    """
    cost = max(0, int(cost))
    async with _session() as db:
        await db.execute("BEGIN IMMEDIATE")
        try:
            cur = await db.execute(
                "UPDATE heroes SET dead = 0, wounded_until = NULL,"
                " state = 'home', busy_ref = NULL"
                " WHERE vk_id = ? AND code = ? AND dead = 1 RETURNING code",
                (int(vk_id), code),
            )
            if await cur.fetchone() is None:
                check = await db.execute(
                    "SELECT 1 FROM heroes WHERE vk_id = ? AND code = ?",
                    (int(vk_id), code),
                )
                exists = await check.fetchone() is not None
                await db.rollback()
                return "alive" if exists else "missing"
            if cost:
                cur = await db.execute(
                    "UPDATE players SET silver = silver - ?"
                    " WHERE vk_id = ? AND silver >= ?",
                    (cost, int(vk_id), cost),
                )
                if cur.rowcount == 0:
                    await db.rollback()
                    return "poor"
            await db.commit()
        except Exception:
            await db.rollback()
            raise
    return "ok"


DAILY_REWARDS = [
    {"wood": 200, "stone": 150},
    {"grain": 250},
    {"gold": 150},
    {"iron": 120},
    {"gold": 250, "grain": 150},
    {"stone": 300, "wood": 300},
    {"silver": 1},
]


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
    """Ежедневная награда. Возвращает (streak, reward) или None, если уже получено.

    День берётся заявкой одним `UPDATE … RETURNING`: сверка идёт по самому
    полю `last_daily`, поэтому два нажатия разом не выдадут награду дважды.
    Раньше день читался отдельным запросом, а писался после выдачи награды —
    в этом окне оба вызова видели «ещё не получено».
    """
    from datetime import date, timedelta

    today = date.today().isoformat()
    yesterday = (date.today() - timedelta(days=1)).isoformat()
    async with _session() as db:
        cur = await db.execute(
            "UPDATE players SET daily_streak ="
            " CASE WHEN last_daily = ? THEN daily_streak + 1 ELSE 1 END,"
            " last_daily = ?"
            " WHERE vk_id = ? AND (last_daily IS NULL OR last_daily != ?)"
            " RETURNING daily_streak",
            (yesterday, today, vk_id, today),
        )
        row = await cur.fetchone()
        if row is None:
            await db.rollback()
            return None
        streak = int(row[0])
        await db.commit()
    reward = DAILY_REWARDS[(streak - 1) % len(DAILY_REWARDS)]
    await apply_loot(vk_id, reward)
    return streak, reward


async def notify_all(text: str) -> int:
    """Вести всем игрокам — для событий, о которых узнаёт весь мир.

    Пишется в те же уведомления, что и личные: у них есть экран «Вести»,
    счётчик непрочитанного и обрезка до сотни записей на игрока.
    """
    ids = await get_players_ids()
    for vk in ids:
        await add_notification(vk, text)
    return len(ids)


async def grant_achievement(vk_id: int, code: str) -> bool:
    async with _session() as db:
        cur = await db.execute(
            "INSERT OR IGNORE INTO achievements (vk_id, code) VALUES (?, ?)",
            (vk_id, code),
        )
        await db.commit()
        return cur.rowcount > 0


async def get_achievements(vk_id: int) -> set:
    async with _session() as db:
        cur = await db.execute(
            "SELECT code FROM achievements WHERE vk_id = ?", (vk_id,)
        )
        return {r[0] for r in await cur.fetchall()}


async def grant_banner(vk_id: int, code: str) -> bool:
    async with _session() as db:
        cur = await db.execute(
            "INSERT OR IGNORE INTO banners (vk_id, code) VALUES (?, ?)",
            (vk_id, code),
        )
        await db.commit()
        return cur.rowcount > 0


async def get_banners(vk_id: int) -> set:
    async with _session() as db:
        cur = await db.execute(
            "SELECT code FROM banners WHERE vk_id = ?", (vk_id,)
        )
        return {r[0] for r in await cur.fetchall()}


async def get_arch_kurgan_state() -> Optional[dict]:
    """Получить состояние Архикургана из БД."""
    async with _session() as db:
        cur = await db.execute(
            "SELECT state FROM arch_kurgan_state WHERE id = 1"
        )
        row = await cur.fetchone()
        if row:
            # Поля снятых механик в старой записи читателя не смущают: их
            # отсекает `game.archkurgan.state_from_raw`.
            return json.loads(row[0])
        return None


async def set_arch_kurgan_state(state: dict) -> None:
    """Сохранить состояние Архикургана в БД."""
    async with _session() as db:
        await db.execute(
            "CREATE TABLE IF NOT EXISTS arch_kurgan_state (id INTEGER PRIMARY KEY, state TEXT NOT NULL)"
        )
        await db.execute(
            "INSERT OR REPLACE INTO arch_kurgan_state (id, state) VALUES (1, ?)",
            (json.dumps(state, ensure_ascii=False, default=list),),
        )
        await db.commit()


async def get_tops_snapshot() -> Optional[dict]:
    """Снапшот списков: время обновления, города и братчины (JSON, одна строка).

    Города и братчины считаются одним проходом по игрокам, поэтому и лежат
    вместе. Старый формат (просто список городов) читается так же — иначе
    первый же запрос после обновления падал бы.
    """
    async with _session() as db:
        cur = await db.execute(
            "SELECT updated_at, data FROM top_snapshot WHERE id = 1"
        )
        row = await cur.fetchone()
        if not row:
            return None
        data = json.loads(row[1])
        if isinstance(data, list):
            # Старый формат (одни города): срок обнуляем, чтобы первый же
            # заход дописал братчины в новый вид снапшота.
            return {"updated_at": 0, "players": data, "clans": []}
        return {"updated_at": int(row[0]),
                "players": data.get("players", []),
                "clans": data.get("clans", [])}


async def set_tops_snapshot(updated_at: int, players: list, clans: list) -> None:
    """Сохранить снапшот списков (перезаписывается раз в сутки)."""
    async with _session() as db:
        await db.execute(
            "CREATE TABLE IF NOT EXISTS top_snapshot (id INTEGER PRIMARY KEY, updated_at INTEGER NOT NULL, data TEXT NOT NULL)"
        )
        await db.execute(
            "INSERT OR REPLACE INTO top_snapshot (id, updated_at, data) VALUES (1, ?, ?)",
            (int(updated_at),
             json.dumps({"players": players, "clans": clans}, ensure_ascii=False)),
        )
        await db.commit()


async def all_clans() -> list:
    """Все братчины: [{id, name, leader_vk_id, members}] — для списков."""
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT c.id, c.name, c.leader_vk_id, COUNT(m.vk_id) AS members"
            " FROM clans c LEFT JOIN clan_members m ON m.clan_id = c.id"
            " GROUP BY c.id ORDER BY c.id"
        )
        return [dict(r) for r in await cur.fetchall()]


async def top_warlords(limit: int = 15) -> list:
    """Воеводы: кто больше всех побил соседей (wins). Пустое не показываем."""
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT name, city_name, wins FROM players"
            " WHERE COALESCE(wins, 0) > 0 ORDER BY wins DESC, silver_earned DESC LIMIT ?",
            (int(limit),),
        )
        return [dict(r) for r in await cur.fetchall()]


async def first_deeds() -> list:
    """Подвиги мира: по каждому достижению — кто взял его первым.

    В SQLite голая колонка рядом с MIN() возвращает строку самого min —
    так «первый» и его время берутся одним запросом.
    """
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT a.code, a.vk_id, MIN(a.earned_at) AS earned_at,"
            " p.name, p.city_name FROM achievements a"
            " LEFT JOIN players p ON p.vk_id = a.vk_id"
            " GROUP BY a.code ORDER BY a.earned_at"
        )
        return [dict(r) for r in await cur.fetchall()]
