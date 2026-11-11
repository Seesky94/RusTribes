# -*- coding: utf-8 -*-
"""
Крепости братчин и дипломатия между братчинами.

Вынесено из db_queries.py; db.py остаётся фасадом.
"""
import time
import aiosqlite


from db_core import _session  # noqa: F401 — соединения живут в ядре


async def get_keep(clan_id: int):
    """Крепость братчины или None."""
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM clan_keeps WHERE clan_id = ?", (clan_id,))
        return await cur.fetchone()


async def get_all_keeps() -> list:
    """Все крепости мира: нужны при выборе клетки под новую."""
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT clan_id, name, x, y, level FROM clan_keeps")
        return [dict(r) for r in await cur.fetchall()]


async def get_keeps_in_area(x0: int, y0: int, x1: int, y1: int) -> list:
    """Крепости братчин в кадре карты — с именем братчины для карточки."""
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT k.clan_id, k.name, k.x, k.y, k.level,"
            " k.science_points, c.name AS clan_name"
            " FROM clan_keeps k LEFT JOIN clans c ON c.id = k.clan_id"
            " WHERE k.x BETWEEN ? AND ? AND k.y BETWEEN ? AND ?",
            (int(x0), int(x1), int(y0), int(y1)))
        return [dict(r) for r in await cur.fetchall()]


async def get_keep_at(x: int, y: int):
    """Крепость в этой клетке или None — одной строкой с именем братчины."""
    rows = await get_keeps_in_area(x, y, x, y)
    return rows[0] if rows else None


async def create_keep(clan_id: int, name: str, x: int, y: int, now: int) -> bool:
    """Ставит Заставу. False — если у братчины крепость уже есть.

    Клетка проверяется набором проверок в `game.keep.place_problem`, но
    окончательное слово за вставкой: `clan_id` — ключ, а повторная Застава
    от той же братчины падает на конфликте, а не заводит вторую.
    """
    async with _session() as db:
        try:
            await db.execute(
                "INSERT INTO clan_keeps (clan_id, name, x, y, level, founded_at)"
                " VALUES (?, ?, ?, ?, 1, ?)",
                (clan_id, name, int(x), int(y), int(now)),
            )
            await db.commit()
        except Exception:
            return False
    return True


async def keep_contrib_add(clan_id: int, vk_id: int, amount: float, cap: int) -> float:
    """Кладёт очки в Скрижаль под потолок ступени. Возвращает принятое число.

    Потолок — часть замысла: он заставляет братчину тратить собранное, а не
    копить на будущее. Приняли меньше, чем несли, — остаток вернёт экран.
    """
    amount = float(amount)
    if amount <= 0:
        return 0.0
    async with _session(isolation_level=None) as db:
        await db.execute("BEGIN IMMEDIATE")
        try:
            cur = await db.execute(
                "SELECT science_points FROM clan_keeps WHERE clan_id = ?", (clan_id,))
            row = await cur.fetchone()
            if row is None:
                await db.execute("ROLLBACK")
                return 0.0
            room = max(0.0, float(cap) - float(row[0] or 0))
            taken = min(amount, room)
            if taken <= 0:
                await db.execute("ROLLBACK")
                return 0.0
            await db.execute(
                "UPDATE clan_keeps SET science_points = science_points + ? WHERE clan_id = ?",
                (taken, clan_id))
            await db.execute(
                "INSERT INTO clan_keep_contrib (clan_id, vk_id, amount) VALUES (?, ?, ?)"
                " ON CONFLICT(clan_id, vk_id) DO UPDATE SET amount = amount + ?",
                (clan_id, vk_id, taken, taken))
            await db.execute("COMMIT")
        except Exception:
            await db.execute("ROLLBACK")
            raise
    return taken


async def get_keep_contrib(clan_id: int, limit: int = 30) -> list:
    """Кто сколько положил в Скрижаль: [{vk_id, amount, name}], больше впереди."""
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT c.vk_id, c.amount, p.name FROM clan_keep_contrib c"
            " LEFT JOIN players p ON p.vk_id = c.vk_id"
            " WHERE c.clan_id = ? ORDER BY c.amount DESC LIMIT ?",
            (clan_id, limit))
        return [dict(r) for r in await cur.fetchall()]


async def get_keep_techs(clan_id: int) -> set:
    """Что братчина изучила в Скрижали (право строить)."""
    async with _session() as db:
        cur = await db.execute(
            "SELECT code FROM clan_keep_techs WHERE clan_id = ?", (clan_id,))
        return {r[0] for r in await cur.fetchall()}


async def get_keep_built(clan_id: int) -> dict:
    """Что братчина отстроила как {код: уровень} — отсюда идут бонусы."""
    async with _session() as db:
        cur = await db.execute(
            "SELECT code, level FROM clan_keep_built WHERE clan_id = ?", (clan_id,))
        return {r[0]: int(r[1] or 1) for r in await cur.fetchall()}


async def keep_bonuses(vk_id: int) -> dict:
    """Что даёт игроку крепость его братчины — одной заявкой.

    Считается на каждом тике игрока (наука братчины и пошлина торгового
    двора), поэтому не пятью запросами, а одним: членство и крепость одним
    JOIN, отстроенные дела — подзапросами по коду и уровню.
    """
    from game.keep import march_bonus, recon_bonus, science_bonus, trade_income

    async with _session() as db:
        cur = await db.execute(
            "SELECT k.level, k.clan_id,"
            " (SELECT level FROM clan_keep_built t WHERE t.clan_id = k.clan_id"
            "  AND t.code = 'knizhnaya_palata') AS palata,"
            " (SELECT level FROM clan_keep_built t WHERE t.clan_id = k.clan_id"
            "  AND t.code = 'storozhevaya_cherta') AS cherta,"
            " (SELECT level FROM clan_keep_built t WHERE t.clan_id = k.clan_id"
            "  AND t.code = 'trakt') AS trakt,"
            " (SELECT level FROM clan_keep_built t WHERE t.clan_id = k.clan_id"
            "  AND t.code = 'torgovy_dvor') AS torg"
            " FROM clan_members m JOIN clan_keeps k ON k.clan_id = m.clan_id"
            " WHERE m.vk_id = ?",
            (vk_id,))
        row = await cur.fetchone()
    if row is None:
        return {"science": 0.0, "recon": 1.0, "march": 0.0, "trade": {},
                "clan_id": None}
    built = {code: level for code, level in (("knizhnaya_palata", row[2]),
                                             ("storozhevaya_cherta", row[3]),
                                             ("trakt", row[4]),
                                             ("torgovy_dvor", row[5])) if level}
    return {"science": science_bonus(built), "recon": recon_bonus(built),
            "march": march_bonus(built), "trade": trade_income(built),
            "clan_id": int(row[1])}


async def start_keep_research(clan_id: int, code: str, sp: float, ready_at: int) -> bool:
    """Начинает **исследование**: списывает очки Скрижали и ставит срок.

    Заявка одним `UPDATE … WHERE tech_code IS NULL AND science_points >= ?`:
    два распоряжения разом не уведут Скрижаль в минус и не начнут два дела
    вместо одного. Исследование лишь открывает право строить — само добро
    братчина возит потом, за ресурсы казны.
    """
    async with _session() as db:
        cur = await db.execute(
            "UPDATE clan_keeps SET science_points = science_points - ?,"
            " tech_code = ?, tech_ready_at = ?"
            " WHERE clan_id = ? AND tech_code IS NULL AND science_points >= ?",
            (float(sp), code, int(ready_at), clan_id, float(sp)))
        await db.commit()
        return cur.rowcount > 0


async def finish_keep_researches_due(now: int, clan_id: int | None = None) -> list:
    """Закрывает созревшие исследования. Возвращает [(clan_id, code)].

    Дело забирает заявка под замком (`BEGIN IMMEDIATE` + пометка «забрано»):
    её закрывают двое — фоновый задачник и ленивая проверка на экране крепости.

    `RETURNING` здесь не годится: он отдаёт уже новые значения, и код дела
    в нём теряется (его же и обнуляем). Поэтому сначала читаем под замком,
    потом помечаем забранным — второй читатель того же уже не увидит.
    """
    out = []
    async with _session(isolation_level=None) as db:
        await db.execute("BEGIN IMMEDIATE")
        try:
            db.row_factory = aiosqlite.Row
            sql = ("SELECT clan_id, tech_code FROM clan_keeps"
                   " WHERE tech_code IS NOT NULL AND tech_ready_at > 0"
                   " AND tech_ready_at <= ?")
            params: tuple = (int(now),)
            if clan_id is not None:
                sql += " AND clan_id = ?"
                params = (int(now), int(clan_id))
            cur = await db.execute(sql, params)
            rows = [dict(r) for r in await cur.fetchall()]
            for r in rows:
                code = r["tech_code"]
                await db.execute(
                    "UPDATE clan_keeps SET tech_code = NULL, tech_ready_at = 0"
                    " WHERE clan_id = ? AND tech_code = ?",
                    (r["clan_id"], code))
                await db.execute(
                    "INSERT OR IGNORE INTO clan_keep_techs (clan_id, code, learned_at)"
                    " VALUES (?, ?, ?)", (r["clan_id"], code, int(now)))
                out.append((int(r["clan_id"]), code))
            await db.execute("COMMIT")
        except Exception:
            await db.execute("ROLLBACK")
            raise
    return out


async def start_keep_build(clan_id: int, code: str, cost: dict, ready_at: int,
                          level: int = 0) -> bool:
    """Начинает **стройку**: берёт ресурсы из казны братчины и ставит срок.

    Тут стерегутся две беды разом: казна не уйдёт в минус и не пойдёт вторая
    стройка вместо первой. Расход и заявка — одним `UPDATE` с условиями
    (`build_code IS NULL` плюс каждое `столбец >= цена`), а если хоть одно
    условие не сошлось — ни одна строка не тронута.
    """
    cols = [c for c in ("gold", "wood", "grain", "stone", "iron") if c in cost]
    if not cols:
        return False
    takes = ", ".join("{0} = {0} - ?".format(c) for c in cols)
    guards = " AND ".join("{} >= ?".format(c) for c in cols)
    async with _session() as db:
        # Заявку берём первой и держим всё одной сделкой: если казны не хватит,
        # откат снимет и заявку, а не оставит висящую стройку без оплаты.
        cur = await db.execute(
            "UPDATE clan_keeps SET build_code = ?, build_ready_at = ?, build_level = ?"
            " WHERE clan_id = ? AND build_code IS NULL",
            (code, int(ready_at), int(level), clan_id))
        if cur.rowcount <= 0:
            await db.rollback()
            return False
        cur = await db.execute(
            "UPDATE clans SET {} WHERE id = ? AND {}".format(takes, guards),
            [int(cost[c]) for c in cols] + [clan_id] + [int(cost[c]) for c in cols])
        if cur.rowcount <= 0:
            await db.rollback()
            return False
        await db.commit()
    return True


async def finish_keep_builds_due(now: int, clan_id: int | None = None) -> list:
    """Закрывает созревшие стройки. Возвращает [(clan_id, code, level)].

    Стройка ступени поднимает уровень крепости; стройка общего дела ложится
    в `clan_keep_built` — оттуда идут бонусы. Заявка та же, под замком.
    """
    from game.keep import MAX_LEVEL, TECH_BY_CODE

    out = []
    async with _session(isolation_level=None) as db:
        await db.execute("BEGIN IMMEDIATE")
        try:
            db.row_factory = aiosqlite.Row
            sql = ("SELECT clan_id, build_code, level, build_level FROM clan_keeps"
                   " WHERE build_code IS NOT NULL AND build_ready_at > 0"
                   " AND build_ready_at <= ?")
            params: tuple = (int(now),)
            if clan_id is not None:
                sql += " AND clan_id = ?"
                params = (int(now), int(clan_id))
            cur = await db.execute(sql, params)
            rows = [dict(r) for r in await cur.fetchall()]
            for r in rows:
                code = r["build_code"]
                level = int(r["level"] or 1)
                built_level = int(r["build_level"] or 0)
                await db.execute(
                    "UPDATE clan_keeps SET build_code = NULL, build_ready_at = 0,"
                    " build_level = 0 WHERE clan_id = ? AND build_code = ?",
                    (r["clan_id"], code))
                tech = TECH_BY_CODE.get(code)
                if tech and tech.raises:
                    level = min(MAX_LEVEL, max(level, int(tech.raises)))
                    await db.execute(
                        "UPDATE clan_keeps SET level = ? WHERE clan_id = ?",
                        (level, r["clan_id"]))
                else:
                    # Здание растёт уровнями: пишем тот, что достраивали.
                    level = max(1, built_level)
                    await db.execute(
                        "INSERT INTO clan_keep_built (clan_id, code, level, built_at)"
                        " VALUES (?, ?, ?, ?)"
                        " ON CONFLICT(clan_id, code) DO UPDATE SET level = ?,"
                        " built_at = ?",
                        (r["clan_id"], code, level, int(now), level, int(now)))
                out.append((int(r["clan_id"]), code, level))
            await db.execute("COMMIT")
        except Exception:
            await db.execute("ROLLBACK")
            raise
    return out


# --- Дипломатия братчин ---


def _diplo_pair(a: int, b: int) -> tuple:
    return (min(int(a), int(b)), max(int(a), int(b)))


async def get_clan_by_name_ci(name: str):
    """Поиск братчины без учёта регистра (SQLite LOWER не умеет кириллицу)."""
    name = (name or "").strip().lower()
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM clans")
        rows = await cur.fetchall()
    for r in rows:
        if (r["name"] or "").lower() == name:
            return r
    return None


async def get_clan_wars(clan_id: int) -> list:
    """Братчины, с которыми у клана объявлена война (для экрана «Бонусы»)."""
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT c.id, c.name FROM clan_diplomacy d JOIN clans c ON "
            "c.id = CASE WHEN d.clan_a = ? THEN d.clan_b ELSE d.clan_a END "
            "WHERE (d.clan_a = ? OR d.clan_b = ?) AND d.kind = 'war'",
            (clan_id, clan_id, clan_id),
        )
        return [dict(r) for r in await cur.fetchall()]


async def get_diplomacy(clan_a: int, clan_b: int):
    """Отношения между братчинами: строка с kind или None."""
    a, b = _diplo_pair(clan_a, clan_b)
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT * FROM clan_diplomacy WHERE clan_a = ? AND clan_b = ?", (a, b))
        row = await cur.fetchone()
        return dict(row) if row else None


async def set_diplomacy(clan_a: int, clan_b: int, kind: str, requested_by: int = 0) -> None:
    """Записывает отношения (alliance_request/alliance/war); война снимает союз."""
    a, b = _diplo_pair(clan_a, clan_b)
    if kind == "war":
        async with _session() as db:
            await db.execute(
                "DELETE FROM clan_diplomacy WHERE clan_a = ? AND clan_b = ?", (a, b))
            await db.commit()
    async with _session() as db:
        await db.execute(
            "INSERT OR REPLACE INTO clan_diplomacy (clan_a, clan_b, kind, requested_by, created_at)"
            " VALUES (?, ?, ?, ?, ?)",
            (a, b, kind, requested_by, int(time.time())))
        await db.commit()


async def remove_diplomacy(clan_a: int, clan_b: int) -> None:
    a, b = _diplo_pair(clan_a, clan_b)
    async with _session() as db:
        await db.execute(
            "DELETE FROM clan_diplomacy WHERE clan_a = ? AND clan_b = ?", (a, b))
        await db.commit()


async def diplomacy_list(clan_id: int) -> list:
    """Связи братчины: [{other_id, name, kind, requested_by}] (войны и союзы первыми)."""
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT d.kind, d.requested_by, c.id AS other_id, c.name"
            " FROM clan_diplomacy d JOIN clans c ON c.id = CASE"
            " WHEN d.clan_a = ? THEN d.clan_b ELSE d.clan_a END"
            " WHERE d.clan_a = ? OR d.clan_b = ?"
            " ORDER BY CASE d.kind WHEN 'war' THEN 0 WHEN 'alliance' THEN 1 ELSE 2 END, c.name",
            (clan_id, clan_id, clan_id))
        return [dict(r) for r in await cur.fetchall()]


async def bump_keep_income(clan_id: int, now: int) -> None:
    """Починить часы «Волов»: расчёт почасового дохода крепости."""
    async with _session() as db:
        await db.execute(
            "UPDATE clan_keeps SET income_at = ? WHERE clan_id = ?",
            (int(now), int(clan_id)))
        await db.commit()
