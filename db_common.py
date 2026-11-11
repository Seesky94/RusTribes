# -*- coding: utf-8 -*-
"""
Игроки, ресурсы и журналы ресурсов: ядро запросов.

Вынесено из db_queries.py; db.py остаётся фасадом.
"""
import logging
import json
import random
import time
import aiosqlite

log = logging.getLogger("game")

from game.nations import START_RESOURCES
from game.buildings import BUILDINGS

from db_core import _session  # noqa: F401 — соединения живут в ядре


def _default_levels() -> dict:
    levels = {b.code: {"level": 0, "target_level": None, "ready_at": None} for b in BUILDINGS}
    levels["gorodishe"]["level"] = 1
    levels["izby"]["level"] = 1
    return levels


async def degrade_random_building(vk_id: int) -> tuple | None:
    """Сносит 1 уровень случайного здания (кроме Городища). Возвращает (код, новый уровень).

    Строка берётся заявкой (`WHERE level >= 1`): раньше уровень читался
    отдельно, а снимался без проверки, поэтому два события разом могли снести
    одно здание дважды и увести уровень в минус.
    """
    levels = await get_levels(vk_id)
    candidates = [
        code for code, d in levels.items()
        if code != "gorodishe" and d["level"] >= 1 and d.get("ready_at") is None
    ]
    if not candidates:
        return None
    random.shuffle(candidates)
    async with _session() as db:
        for code in candidates:
            cur = await db.execute(
                "UPDATE buildings SET level = level - 1"
                " WHERE vk_id = ? AND code = ? AND level >= 1 AND ready_at IS NULL"
                " RETURNING level",
                (vk_id, code),
            )
            row = await cur.fetchone()
            if row is None:
                # Эту уже сняли под нами — берём следующую, а не долбим ту же.
                continue
            await db.commit()
            return code, int(row[0])
        await db.rollback()
    return None


async def get_player(vk_id: int):
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM players WHERE vk_id = ?", (vk_id,))
        return await cur.fetchone()


async def _city_cell_problem(conn, vk_id: int, x: int, y: int) -> str | None:
    """Почему клетку нельзя занять городом; вызывается под BEGIN IMMEDIATE."""
    from game import worldmap

    x, y = int(x), int(y)
    if not (0 <= x < worldmap.SIZE and 0 <= y < worldmap.SIZE) \
            or worldmap.is_special_cell(x, y):
        return "invalid"
    checks = (
        ("city", "SELECT 1 FROM players WHERE map_x = ? AND map_y = ? AND vk_id != ? LIMIT 1",
         (x, y, int(vk_id))),
        ("estate", "SELECT 1 FROM estates WHERE x = ? AND y = ? "
         "AND (expires_at IS NULL OR expires_at > ?) LIMIT 1",
         (x, y, int(time.time()))),
        ("camp", "SELECT 1 FROM camps WHERE x = ? AND y = ? LIMIT 1", (x, y)),
        ("keep", "SELECT 1 FROM clan_keeps WHERE x = ? AND y = ? LIMIT 1", (x, y)),
    )
    for reason, sql, params in checks:
        if await (await conn.execute(sql, params)).fetchone():
            return reason
    return None


async def create_player(vk_id: int, name: str, nation: str,
                        x: int | None = None, y: int | None = None) -> bool:
    """Создаёт игрока; координаты при передаче занимают клетку атомарно.

    False означает, что клетка уже занята/недопустима. Игрок и его стартовые
    данные тогда не создаются, чтобы повторный выбор места не оставил пол-аккаунта.
    """
    if (x is None) != (y is None):
        raise ValueError("x и y нужно передавать вместе")
    res = START_RESOURCES
    now = int(time.time())
    async with _session() as db:
        if x is not None:
            await db.execute("BEGIN IMMEDIATE")
            problem = await _city_cell_problem(db, vk_id, x, y)
            if problem:
                await db.rollback()
                return False
        await db.execute(
            "INSERT INTO players (vk_id, name, nation, gold, wood, grain, stone, iron, silver,"
            " last_tick, city_name, menu, science_points, map_x, map_y)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (vk_id, name, nation, res["gold"], res["wood"], res["grain"],
             res["stone"], res["iron"], res["silver"], now, "Новое городище", "main",
             __import__("game.nations", fromlist=["START_SCIENCE"]).START_SCIENCE,
             x, y),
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
    return True


async def claim_city_coords(vk_id: int, x: int, y: int,
                            silver_cost: int = 0) -> str:
    """Атомарно занимает свободную клетку и при необходимости списывает серебро.

    Результат: ``ok``, ``city``, ``estate``, ``camp``, ``keep``, ``invalid``,
    ``poor`` или ``missing``.
    Проверка и запись идут под одной SQLite write-lock, так что два игрока,
    выбравшие клетку одновременно, не могут оба получить её.
    """
    x, y = int(x), int(y)
    silver_cost = max(0, int(silver_cost))
    async with _session() as db:
        await db.execute("BEGIN IMMEDIATE")
        try:
            problem = await _city_cell_problem(db, vk_id, x, y)
            if problem:
                await db.rollback()
                return problem
            if silver_cost:
                cur = await db.execute(
                    "UPDATE players SET silver = silver - ?"
                    " WHERE vk_id = ? AND silver >= ?",
                    (silver_cost, int(vk_id), silver_cost),
                )
                if cur.rowcount == 0:
                    await db.rollback()
                    return "poor"
            cur = await db.execute(
                "UPDATE players SET map_x = ?, map_y = ? WHERE vk_id = ?",
                (x, y, int(vk_id)),
            )
            if cur.rowcount == 0:
                await db.rollback()
                return "missing"
            await db.commit()
        except Exception:
            await db.rollback()
            raise
    if silver_cost:
        await log_res(int(vk_id), "city", {"silver": -silver_cost}, "перенос городища")
    return "ok"


async def get_levels(vk_id: int) -> dict:
    """{code: {'level': int, 'target_level': int|None, 'ready_at': int|None}}"""
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT code, level, target_level, ready_at FROM buildings WHERE vk_id = ?",
            (vk_id,),
        )
        rows = {r["code"]: dict(r) for r in await cur.fetchall()}
    for code, data in _default_levels().items():
        rows.setdefault(code, data)
    return rows


async def log_res(vk_id: int, kind: str, changes: dict, note: str = "",
                  merge_sec: int = 0) -> None:
    """Движение ресурсов игрока в журнал: + нашли, − ушло.

    Журнал не должен решать судьбу игры: если запись не удалась (база занята),
    игрок всё равно получает своё — в лог уходит предупреждение, а не исключение.
    ``merge_sec`` — сколько секунд дописывать в последнюю строку того же вида:
    жалование капает каждым тиком, и строка на тик — это флуд, а не след.
    """
    items = [(r, int(v)) for r, v in (changes or {}).items() if int(v or 0)]
    if not items:
        return
    now = int(time.time())
    try:
        async with _session() as db:
            for res, amount in items:
                if merge_sec:
                    cur = await db.execute(
                        "SELECT id, ts FROM res_log WHERE vk_id = ? AND kind = ?"
                        " AND resource = ? ORDER BY id DESC LIMIT 1",
                        (vk_id, kind, res))
                    row = await cur.fetchone()
                    if row is not None and now - int(row[1]) <= merge_sec:
                        await db.execute(
                            "UPDATE res_log SET amount = amount + ?, ts = ?,"
                            " note = ? WHERE id = ?",
                            (amount, now, note or None, int(row[0])))
                        continue
                await db.execute(
                    "INSERT INTO res_log (vk_id, ts, kind, resource, amount, note)"
                    " VALUES (?, ?, ?, ?, ?, ?)",
                    (vk_id, now, kind, res, amount, note or None))
            await db.commit()
    except Exception as exc:  # журнал — свидетель, а не распорядитель
        log.warning("res_log: не записал %s игроку %s: %s", kind, vk_id, exc)


async def get_res_log(vk_id: int, limit: int = 10, offset: int = 0) -> list:
    """Движения игрока (новые первыми) — страница журнала или след за записью."""
    sql = ("SELECT id, ts, kind, resource, amount, note, refunded"
           " FROM res_log WHERE vk_id = ? ORDER BY id DESC LIMIT ?")
    params: list = [vk_id, int(limit)]
    if offset:
        sql += " OFFSET ?"
        params.append(int(offset))
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(sql, params)
        return [dict(r) for r in await cur.fetchall()]


async def count_res_log(vk_id: int) -> int:
    async with _session() as db:
        cur = await db.execute("SELECT COUNT(*) FROM res_log WHERE vk_id = ?", (vk_id,))
        row = await cur.fetchone()
        return int(row[0] or 0) if row else 0


async def count_res_log_older(cutoff: int) -> int:
    """Сколько записей журнала старше границы — для плана уборки."""
    async with _session() as db:
        cur = await db.execute("SELECT COUNT(*) FROM res_log WHERE ts < ?",
                              (int(cutoff),))
        row = await cur.fetchone()
        return int(row[0] or 0) if row else 0


async def prune_res_log(cutoff: int) -> int:
    """Убрать старые записи журнала (возраст решает уборщик, а не память)."""
    async with _session() as db:
        cur = await db.execute("DELETE FROM res_log WHERE ts < ?", (int(cutoff),))
        await db.commit()
        return cur.rowcount


async def res_log_row(entry_id: int):
    """Одна запись журнала — для разбора и возврата по ней (None — нет такой)."""
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM res_log WHERE id = ?", (int(entry_id),))
        row = await cur.fetchone()
        return dict(row) if row else None


async def refund_res_log(entry_id: int) -> dict:
    """Возврат по записи журнала: что ушло — вернётся, что пришло — уйдёт.

    Отметка `refunded` ставится заявкой (`UPDATE … WHERE refunded = 0`): по
    одной и той же записи возврат проходит ровно раз, сколько бы раз её ни
    открыли. Сам возврат тоже ложится в журнал (вид `refund`) — след остаётся,
    и видно, кто когда что вернул. Возврат уважает потолок амбаров: что не
    влезло, то в остатке, и об этом игроку говорят прямо.
    """
    row = await res_log_row(entry_id)
    if row is None:
        return {"ok": False, "why": "Записи с таким номером нет."}
    if row["kind"] == "refund":
        return {"ok": False, "why": "Эта запись сама о возврате.", "row": row}
    async with _session() as db:
        claim = await db.execute(
            "UPDATE res_log SET refunded = 1 WHERE id = ? AND refunded = 0",
            (int(entry_id),))
        await db.commit()
        if claim.rowcount == 0:
            return {"ok": False, "why": "По этой записи уже возвращали.", "row": row}
    vk_id, resource = int(row["vk_id"]), row["resource"]
    amount = int(row["amount"])
    note = "возврат по записи #{}".format(int(entry_id))
    left = {}
    try:
        if amount > 0:
            # Это была находка — забираем назад ровно то, что ещё цело: больше,
            # чем у игрока есть, не снять, и об этом надо сказать владельцу.
            player = await get_player(vk_id)
            have = int(dict(player).get(resource, 0) or 0) if player else 0
            take = min(amount, have)
            if take > 0:
                await deduct_resources(vk_id, {resource: take}, kind="refund",
                                       note=note)
            if amount > take:
                left = {resource: amount - take}
        else:
            left = await apply_loot(vk_id, {resource: -amount}, kind="refund",
                                    note=note)
    except Exception:
        # Не вернули — снимаем отметку, чтобы запись не осталась «возвращённой».
        async with _session() as db:
            await db.execute("UPDATE res_log SET refunded = 0 WHERE id = ?",
                             (int(entry_id),))
            await db.commit()
        raise
    return {"ok": True, "row": row, "left": left}


async def spend_resources(vk_id: int, costs: dict, kind: str = "spend",
                          note: str = "") -> bool:
    if not costs:
        return True
    sets = ", ".join(f"{res} = {res} - ?" for res in costs)
    where = " AND ".join(f"{res} >= ?" for res in costs)
    params = [*costs.values(), vk_id, *costs.values()]
    async with _session() as db:
        cur = await db.execute(
            f"UPDATE players SET {sets} WHERE vk_id = ? AND {where}", params
        )
        await db.commit()
        paid = cur.rowcount > 0
    if paid:
        await log_res(vk_id, kind, {r: -int(v) for r, v in costs.items()}, note)
    return paid


async def save_resources(vk_id: int, res: dict, frac: dict | None = None,
                        moves: dict | None = None, kind: str = "tick",
                        note: str = "", loyalty: float | None = None) -> None:
    """Сохранить ресурсы игрока (и дробные остатки, если переданы).

    ``moves`` — насколько изменился каждый ресурс за этот проход: тик считает
    добычу и жалование сам, и только он знает разницу. Считать её здесь было
    бы вторым чтением базы на каждое действие игрока.

    ``loyalty`` — верность рати (`game/loyalty.py`): в ресурсы её не кладём,
    иначе она попала бы в журнал движений как добро.
    """
    import json
    keys = list(res.keys())
    sets = ", ".join(f"{k} = ?" for k in keys)
    values = list(res.values())
    if "silver" in res:
        # Счётчик добытого серебра растёт на прирост остатка: сюда пишет тик
        # владений, а приход из боёв и событий идёт через apply_loot.
        # SQLite считает выражение по СТАРОМУ значению строки, поэтому
        # разница берётся до обновления, а трата счётчик не трогает.
        sets += ", silver_earned = silver_earned + max(0, ? - silver)"
        values.append(res["silver"])
    # Фракционный остаток (res_frac) хранится JSON-строкой, чтобы добыча
    # меньше 1 единицы за тик не терялась на int().
    if frac is not None:
        values.append(json.dumps(frac, ensure_ascii=False))
        sets += ", res_frac = ?"
    if loyalty is not None:
        values.append(float(loyalty))
        sets += ", loyalty = ?"
    async with _session() as db:
        await db.execute(
            f"UPDATE players SET {sets}, last_tick = ? WHERE vk_id = ?",
            [*values, int(time.time()), vk_id],
        )
        await db.commit()
    if moves:
        import config as _cfg
        await log_res(vk_id, kind, moves, note, merge_sec=_cfg.RES_LOG_TICK_MERGE_SEC)


async def set_city_name(vk_id: int, name: str) -> None:
    async with _session() as db:
        await db.execute("UPDATE players SET city_name = ? WHERE vk_id = ?", (name, vk_id))
        await db.commit()


async def set_player_name(vk_id: int, name: str) -> None:
    """Игровой ник (players.name) — отдельно от названия городища."""
    async with _session() as db:
        await db.execute("UPDATE players SET name = ? WHERE vk_id = ?", (name, vk_id))
        await db.commit()


async def name_taken(name: str, exclude_vk: int = 0) -> bool:
    """Занят ли ник другим игроком. Сравниваем в Python: SQLite не умеет
    lower() для кириллицы, а на «волк» и «Волк» это один и тот же игрок."""
    clean = " ".join((name or "").split()).casefold()
    if not clean:
        return False
    async with _session() as db:
        cur = await db.execute("SELECT name FROM players WHERE vk_id != ?", (int(exclude_vk),))
        for row in await cur.fetchall():
            if " ".join((row[0] or "").split()).casefold() == clean:
                return True
    return False


async def set_menu(vk_id: int, menu: str) -> None:
    async with _session() as db:
        await db.execute("UPDATE players SET menu = ? WHERE vk_id = ?", (menu, vk_id))
        await db.commit()


async def get_sciences(vk_id: int) -> set:
    async with _session() as db:
        cur = await db.execute("SELECT code FROM sciences WHERE vk_id = ?", (vk_id,))
        return {row[0] for row in await cur.fetchall()}


async def get_players_ids(min_created_hours: float = 0) -> list:
    async with _session() as db:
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
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM players")
        return [dict(r) for r in await cur.fetchall()]


async def find_player_by_name(query: str, exclude_vk: int | None = None) -> dict | None:
    """Игрок по названию городища или имени — для команды «игрок <имя>».

    Сначала точное совпадение названия города (без учёта регистра), потом —
    по началу названия, затем по имени игрока. Возвращает dict или None.
    """
    q = (query or "").strip().lower()
    if not q:
        return None
    players = await get_all_players()
    if exclude_vk is not None:
        players = [p for p in players if int(p["vk_id"]) != int(exclude_vk)]

    def _city(p):
        return (p.get("city_name") or "").strip().lower()

    for p in players:
        if _city(p) == q:
            return p
    for p in players:
        if _city(p).startswith(q):
            return p
    for p in players:
        if (p.get("name") or "").strip().lower() == q:
            return p
    return None


async def execute_update(sql: str, params: tuple = ()) -> None:
    """Выполняет UPDATE/DELETE запрос."""
    async with _session() as db:
        await db.execute(sql, params)
        await db.commit()


async def get_players_with_pending(now: int) -> list:
    """vk_id игроков, у которых есть что завершиться в фоне.

    Только такие нуждаются в фоновом тике: созрела стройка/найм/исследование,
    вернулась экспедиция/разведка/патруль/шпион/поход/караван или не пройдена
    цепочка поручений. Игроки без активных таймеров и с пройденными
    поручениями тикаются лениво — при следующем сообщении.
    """
    rows = None
    async with _session() as db:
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
                "  UNION SELECT vk_from AS vk_id FROM transfers WHERE ready_at <= ?"
                "  UNION SELECT vk_id FROM players WHERE quest_step < 10"
                ")",
                # quest_step < 10 — порог «поручения ещё не все пройдены»
                # (совпадает с len(QUESTS) в game/quests.py).
                (now, now, now, now, now, now, now, now),
            )
            rows = [r[0] for r in await cur.fetchall()]
        except Exception:
            rows = None
    if rows is None:
        # Очень старая база без каких-то таблиц — откат на полный обход
        # (уже после закрытия соединения, чтобы не держать блокировку).
        return await get_players_ids()
    return rows


async def reset_player(vk_id: int) -> None:
    """Полный сброс прогресса игрока (для «начать заново»):
    стирает реальный аккаунт и все его данные.
    Клан главы распускается, иначе — выход из братчины."""
    async with _session() as db:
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


async def apply_loot(vk_id: int, loot: dict, silver_is_earned: bool = True,
                    kind: str = "loot", note: str = "") -> dict:
    """Добавляет добычу с учётом вместимости амбаров (серебро — без лимита).

    ``silver_is_earned=False`` — для серебра, которое игрок получает обратно,
    а не добывает (выдача из казны братчины): иначе его можно было бы гонять
    по кругу «взнос в казну → выдача» и накручивать славу за добытое серебро.

    **Возвращает то, что в амбары не влезло** (`{ресурс: остаток}`): караван
    по этому остатку возвращает добро отправителю, а не теряет его молча
    (см. `game/sweepers._deliver_caravan`). Серебро умещается всегда и в остаток
    не попадает.
    """
    from game.buildings import city_storage_cap

    player = await get_player(vk_id)
    levels = await get_levels(vk_id)
    # Потолок — тот же, что у тика и на экране (с наукой «Житница»). Пока тут
    # стоял голый `storage_cap`, начисление писалось как `min(запас + приход,
    # 90 000)`: у игрока с 108 000 в амбарах любое событие или караван ОБРЕЗАЛИ
    # запас ВНИЗ до 90 000 — находка «+630 еды» съедала 18 000 еды.
    cap = city_storage_cap(levels, await get_sciences(vk_id))
    sets = []
    params = []
    left = {}
    landed = {}
    for res_name, amount in loot.items():
        if res_name == "silver":
            sets.append("silver = silver + ?")
            params.append(amount)
            landed["silver"] = int(amount)
            if silver_is_earned:
                sets.append("silver_earned = silver_earned + ?")
                params.append(amount)
        else:
            before = player[res_name] or 0
            if before + amount > cap:
                left[res_name] = round(before + amount - cap, 3)
            landed[res_name] = int(amount) - int(max(0, round(before + amount - cap, 3)))
            sets.append(f"{res_name} = min({res_name} + ?, ?)")
            params.extend([amount, cap])
    if not sets:
        return {}
    async with _session() as db:
        await db.execute(
            f"UPDATE players SET {', '.join(sets)} WHERE vk_id = ?",
            [*params, vk_id],
        )
        await db.commit()
    # В журнал идёт только то, что ЛЕГЛО в амбары: если часть не влезла и
    # уехала назад, обещать игроку полную добычу в следе нельзя.
    await log_res(vk_id, kind, landed, note)
    return left


async def add_gold(vk_id: int, amount: int, kind: str = "loot",
                   note: str = "") -> None:
    """Начисляет золото напрямую, без учёта вместимости амбаров."""
    if not amount:
        return
    async with _session() as db:
        await db.execute(
            "UPDATE players SET gold = gold + ? WHERE vk_id = ?", (amount, vk_id)
        )
        await db.commit()
    await log_res(vk_id, kind, {"gold": int(amount)}, note)


async def deduct_resources(vk_id: int, costs: dict, kind: str = "raid",
                           note: str = "") -> None:
    """Списывает ресурсы без проверки остатка (урон по городу): минус в журнал."""
    if not costs:
        return
    sets = ", ".join(f"{res} = max({res} - ?, 0)" for res in costs)
    async with _session() as db:
        await db.execute(
            f"UPDATE players SET {sets} WHERE vk_id = ?",
            [*costs.values(), vk_id],
        )
        await db.commit()
    await log_res(vk_id, kind, {r: -int(v) for r, v in costs.items()}, note)
