# -*- coding: utf-8 -*-
"""
Братчины: места, заявки, казна, события и караваны.

Вынесено из db_queries.py; db.py остаётся фасадом.
"""
import json
import time
import aiosqlite


from db_core import _session  # noqa: F401 — соединения живут в ядре

from db_common import get_player
from db_common import spend_resources
from db_common import apply_loot
from db_common import log_res
from db_keep import get_keep_built


async def create_clan(leader_vk_id: int, name: str) -> int:
    """Заводит братчину и записывает главу — одним замком (`BEGIN IMMEDIATE`).

    Проверки идут по тому же состоянию, которое потом меняется: раньше
    «свободен ли глава» и «свободно ли имя» читались отдельными запросами, а
    писались после, поэтому два одновременных «братчина создать» от одного
    игрока могли завести два клана, из которых один тут же оставался без
    единого участника. Осиротевшие членства (ссылки на удалённый клан)
    по-прежнему вычищаются — из-за них создание и падало.
    Повтор имени по-прежнему роняет `IntegrityError` (проверка уникальности — в схеме).
    """
    async with _session(isolation_level=None) as db:
        await db.execute("BEGIN IMMEDIATE")
        try:
            cur = await db.execute(
                "SELECT m.clan_id FROM clan_members m JOIN clans c ON c.id = m.clan_id"
                " WHERE m.vk_id = ?", (leader_vk_id,))
            if await cur.fetchone() is not None:
                await db.execute("ROLLBACK")
                return None
            # Строка на удалённый клан блокировала создание — снимаем её.
            await db.execute("DELETE FROM clan_members WHERE vk_id = ?", (leader_vk_id,))
            cur = await db.execute(
                "INSERT INTO clans (name, leader_vk_id) VALUES (?, ?)",
                (name, leader_vk_id),
            )
            clan_id = cur.lastrowid
            await db.execute(
                "INSERT INTO clan_members (vk_id, clan_id, role) VALUES (?, ?, 'leader')",
                (leader_vk_id, clan_id),
            )
            await db.execute("COMMIT")
        except Exception:
            await db.execute("ROLLBACK")
            raise
    return clan_id


async def rename_clan(clan_id: int, name: str) -> None:
    """Переименование братчины (глава)."""
    async with _session() as db:
        await db.execute("UPDATE clans SET name = ? WHERE id = ?", (name, clan_id))
        await db.commit()


async def get_clan(clan_id: int):
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM clans WHERE id = ?", (clan_id,))
        return await cur.fetchone()


async def get_member_clan(vk_id: int):
    """Клан игрока или None.

    Вместе с членством отдаём и чины братчины (`member_post` — свой, `post_*` —
    кто держит остальные): права считаются по этой же строке, без второго
    запроса на каждую проверку (см. game/clan_rights.py).
    """
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT c.*, m.role AS member_role, m.post AS member_post,"
            " (SELECT vk_id FROM clan_members WHERE clan_id = c.id AND post = 'voivode') AS post_voivode,"
            " (SELECT vk_id FROM clan_members WHERE clan_id = c.id AND post = 'treasurer') AS post_treasurer,"
            " (SELECT vk_id FROM clan_members WHERE clan_id = c.id AND post = 'scout') AS post_scout,"
            " (SELECT vk_id FROM clan_members WHERE clan_id = c.id AND post = 'envoy') AS post_envoy"
            " FROM clans c JOIN clan_members m ON m.clan_id = c.id"
            " WHERE m.vk_id = ?",
            (vk_id,),
        )
        return await cur.fetchone()


async def assign_clan_post(clan_id: int, vk_id: int, post: str) -> bool:
    """Отдать чин участнику: чина держит один человек — прежний его теряет.

    Снятие и выдача — в одной заявке (BEGIN IMMEDIATE), иначе два назначения
    разом оставляли бы двух воевод. `post` пустой — снять чин.
    """
    async with _session() as db:
        await db.execute("BEGIN IMMEDIATE")
        if post:
            await db.execute(
                "UPDATE clan_members SET post = '' WHERE clan_id = ? AND post = ?",
                (clan_id, post),
            )
        cur = await db.execute(
            "UPDATE clan_members SET post = ? WHERE vk_id = ? AND clan_id = ?",
            (post or "", vk_id, clan_id),
        )
        await db.commit()
        return cur.rowcount > 0


async def clan_posts(clan_id: int) -> dict:
    """Кто в братчине держит чины: {код чина: имя держащего}."""
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT m.post, p.name FROM clan_members m JOIN players p ON p.vk_id = m.vk_id"
            " WHERE m.clan_id = ? AND m.post != ''",
            (clan_id,),
        )
        return {r["post"]: r["name"] for r in await cur.fetchall()}


async def set_clan_role(vk_id: int, role: str) -> bool:
    async with _session() as db:
        cur = await db.execute(
            "UPDATE clan_members SET role = ? WHERE vk_id = ?", (role, vk_id)
        )
        await db.commit()
        return cur.rowcount > 0


async def get_clan_role(vk_id: int) -> str:
    async with _session() as db:
        cur = await db.execute("SELECT role FROM clan_members WHERE vk_id = ?", (vk_id,))
        row = await cur.fetchone()
        return row[0] if row else "member"


async def log_raid(vk_id: int, target_vk_id: int, x: int, y: int,
                   kind: str = "rob") -> None:
    """Запись о городском ударе для дневного лимита (марши после боя удаляются)."""
    async with _session() as db:
        await db.execute(
            "INSERT INTO raid_log (vk_id, target_vk_id, x, y, ts, kind)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            (vk_id, target_vk_id, x, y, int(time.time()), kind),
        )
        await db.execute("DELETE FROM raid_log WHERE ts < ?", (int(time.time()) - 3 * 86400,))
        await db.commit()


async def count_recent_raids(vk_id: int, x: int, y: int, within_sec: int,
                             kind: str | None = None) -> int:
    """Сколько ударов по городу за окно; kind сужает счёт до одного вида."""
    sql = "SELECT COUNT(*) FROM raid_log WHERE vk_id = ? AND x = ? AND y = ? AND ts >= ?"
    args: list = [vk_id, int(x), int(y), int(time.time()) - within_sec]
    if kind:
        sql += " AND kind = ?"
        args.append(kind)
    async with _session() as db:
        cur = await db.execute(sql, args)
        return (await cur.fetchone())[0]


# Дневной лимит набегов ватаг считается по raid_log (target_vk_id = 0). Здесь
# раньше стояла ещё одна такая же функция по battle_history — её молча закрывал
# этот второй def с тем же именем, поэтому мёртвая копия убрана.


async def count_recent_wataga_raids(vk_id: int, within_sec: int) -> int:
    """Набеги ватаг по игроку за окно (для дневного лимита): raid_log с target_vk_id = 0."""
    async with _session() as db:
        cur = await db.execute(
            "SELECT COUNT(*) FROM raid_log WHERE vk_id = ? AND target_vk_id = 0 AND ts >= ?",
            (vk_id, int(time.time()) - within_sec),
        )
        return (await cur.fetchone())[0]


async def add_population_debt(vk_id: int, delta: int) -> None:
    """Угнанные/потерянные жители: возвращаются постепенно (см. game/tick.py)."""
    async with _session() as db:
        await db.execute(
            "UPDATE players SET population_debt = MAX(0, population_debt + ?) WHERE vk_id = ?",
            (delta, vk_id),
        )
        await db.commit()


async def join_clan(vk_id: int, clan_id: int) -> bool:
    """Вступление в братчину заявкой. False — игрок уже в другой братчине.

    Членство одно на игрока (первичный ключ по `vk_id`), но раньше оно
    перезаписывалось вслепую (`INSERT OR REPLACE`): пришедшее в тот же момент
    второе приглашение уводило игрока из первой братчины вместе с его ролью,
    а глава мог оказаться участником чужого клана. Теперь повтор в ту же
    братчину — «уже здесь» (роль цела), в чужую — отказ.
    """
    async with _session(isolation_level=None) as db:
        await db.execute("BEGIN IMMEDIATE")
        try:
            cur = await db.execute(
                "SELECT 1 FROM clans WHERE id = ?", (clan_id,))
            if await cur.fetchone() is None:
                await db.execute("ROLLBACK")
                return False
            cur = await db.execute(
                "SELECT clan_id, role FROM clan_members WHERE vk_id = ?", (vk_id,))
            row = await cur.fetchone()
            if row is None:
                await db.execute(
                    "INSERT INTO clan_members (vk_id, clan_id, role) VALUES (?, ?, 'member')",
                    (vk_id, clan_id),
                )
                await db.execute("COMMIT")
                return True
            if int(row[0]) == int(clan_id):
                # Уже здесь: роль и участие не трогаем.
                await db.execute("ROLLBACK")
                return True
            await db.execute("ROLLBACK")
            return False
        except Exception:
            await db.execute("ROLLBACK")
            raise


async def leave_clan(vk_id: int) -> int | None:
    """Выход из клана. Возвращает clan_id или None.

    Строка берётся заявкой (`DELETE … RETURNING`): два одновременных выхода
    (своим ходом и исключением главы) вернут clan_id один раз, а не доложат
    о выходе дважды.
    """
    async with _session() as db:
        cur = await db.execute(
            "DELETE FROM clan_members WHERE vk_id = ? RETURNING clan_id", (vk_id,))
        row = await cur.fetchone()
        await db.commit()
        return row[0] if row else None


# --- Приглашения и заявки в братчину (clan_pending) ---
# kind: 'invite' — глава пригласил игрока; 'apply' — игрок подал заявку.


async def add_clan_pending(clan_id: int, vk_id: int, kind: str) -> bool:
    """Создать приглашение/заявку. False, если такая уже есть.

    Заявку держит уникальность `(clan_id, vk_id, kind)`: вставка идёт
    `INSERT OR IGNORE`, а ответ считается по числу вставленных строк — тот же
    результат, что и раньше, но без глотания настоящих ошибок БД.
    """
    async with _session() as db:
        cur = await db.execute(
            "INSERT OR IGNORE INTO clan_pending (clan_id, vk_id, kind, created_at)"
            " VALUES (?, ?, ?, ?)",
            (clan_id, vk_id, kind, int(time.time())),
        )
        await db.commit()
        return cur.rowcount > 0


async def get_clan_pending(clan_id: int, kind: str) -> list:
    """Ожидающие заявки/приглашения братчины (новые первыми)."""
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT * FROM clan_pending WHERE clan_id = ? AND kind = ? ORDER BY id",
            (clan_id, kind),
        )
        return [dict(r) for r in await cur.fetchall()]


async def get_pending_for_player(vk_id: int, kind: str) -> list:
    """Приглашения/заявки игрока (новые первыми)."""
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT * FROM clan_pending WHERE vk_id = ? AND kind = ? ORDER BY id DESC",
            (vk_id, kind),
        )
        return [dict(r) for r in await cur.fetchall()]


async def remove_clan_pending(pending_id: int) -> None:
    async with _session() as db:
        await db.execute("DELETE FROM clan_pending WHERE id = ?", (pending_id,))
        await db.commit()


async def cleanup_old_pending(now: int, max_age_sec: int = 3 * 86400) -> int:
    """Чистит протухшие приглашения/заявки старше max_age_sec."""
    async with _session() as db:
        cur = await db.execute(
            "DELETE FROM clan_pending WHERE created_at < ?", (now - max_age_sec,)
        )
        await db.commit()
        return cur.rowcount or 0


# --- События и караваны ---


async def get_event_candidates(now: int) -> list:
    """Игроки, которым пора выдать случайное событие."""
    async with _session() as db:
        cur = await db.execute("SELECT vk_id FROM event_log WHERE next_at <= ?", (now,))
        return [r[0] for r in await cur.fetchall()]


async def get_eventless_players() -> list:
    """Игроки без расписания событий — им надо выдать первое событие."""
    async with _session() as db:
        cur = await db.execute(
            "SELECT vk_id FROM players WHERE vk_id NOT IN (SELECT vk_id FROM event_log)"
        )
        return [r[0] for r in await cur.fetchall()]


async def reschedule_event(vk_id: int, next_at: int) -> None:
    async with _session() as db:
        await db.execute(
            "INSERT INTO event_log (vk_id, next_at) VALUES (?, ?)"
            " ON CONFLICT(vk_id) DO UPDATE SET next_at = excluded.next_at",
            (vk_id, next_at),
        )
        await db.commit()


async def spawn_caravan(vk_id: int, expires_at: int, loot: dict, guards: int) -> None:
    """Купеческий караван у ворот: ждёт решения, пока не уйдёт."""
    async with _session() as db:
        await db.execute(
            "INSERT OR REPLACE INTO caravan_raids (vk_id, expires_at, loot_json, guards)"
            " VALUES (?, ?, ?, ?)",
            (vk_id, expires_at, json.dumps(loot, ensure_ascii=False), guards),
        )
        await db.commit()


async def get_caravan(vk_id: int):
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM caravan_raids WHERE vk_id = ?", (vk_id,))
        return await cur.fetchone()


async def remove_caravan(vk_id: int) -> None:
    async with _session() as db:
        await db.execute("DELETE FROM caravan_raids WHERE vk_id = ?", (vk_id,))
        await db.commit()


async def cleanup_expired_caravans(now: int) -> int:
    """Караваны, не разграбленные в срок, уходят мимо."""
    async with _session() as db:
        cur = await db.execute("DELETE FROM caravan_raids WHERE expires_at < ?", (now,))
        await db.commit()
        return cur.rowcount or 0


async def clan_member_ids(clan_id: int) -> list:
    async with _session() as db:
        cur = await db.execute(
            "SELECT vk_id FROM clan_members WHERE clan_id = ?", (clan_id,)
        )
        return [r[0] for r in await cur.fetchall()]


async def clan_members_info(clan_id: int) -> list:
    """Участники братчины: [{vk_id, name, city_name, role}] (глава первым)."""
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT m.vk_id, m.role, m.post, p.name, p.city_name FROM clan_members m"
            " JOIN players p ON p.vk_id = m.vk_id WHERE m.clan_id = ?"
            " ORDER BY CASE m.role WHEN 'leader' THEN 0 WHEN 'officer' THEN 1 ELSE 2 END, m.vk_id",
            (clan_id,),
        )
        return [dict(r) for r in await cur.fetchall()]


async def clan_science_inputs(clan_id: int) -> list:
    """Всё, из чего складывается наука братчины, — по строке на участника.

    Прибавка у каждого своя (двор, капище, науки, знамёна), но данные берём
    четырьмя заявками на всю братчину, а не тремя на каждого её участника:
    экран Скрижали показывает, сколько она собирает в час, и стучаться за
    каждым по три раза было бы расточительно.

    Возвращает [{vk_id, levels, learned, banners}] — ровно в том виде, в каком
    это ждут `game.tick.science_per_hour` и `game.banners.banner_effects`.
    Считать их тут нельзя: числа о зданиях и науках живут в игре, и второй
    список «какие здания дают науку» разъехался бы с первым.
    """
    async with _session() as db:
        cur = await db.execute(
            "SELECT vk_id FROM clan_members WHERE clan_id = ?", (clan_id,))
        members = {int(row[0]): {"vk_id": int(row[0]), "levels": {},
                                 "learned": set(), "banners": set()}
                   for row in await cur.fetchall()}
        if not members:
            return []
        cur = await db.execute(
            "SELECT b.vk_id, b.code, b.level FROM buildings b"
            " JOIN clan_members m ON m.vk_id = b.vk_id WHERE m.clan_id = ?",
            (clan_id,))
        for vk_id, code, level in await cur.fetchall():
            if int(vk_id) in members:
                members[int(vk_id)]["levels"][code] = {"level": int(level or 0)}
        cur = await db.execute(
            "SELECT s.vk_id, s.code FROM sciences s"
            " JOIN clan_members m ON m.vk_id = s.vk_id WHERE m.clan_id = ?",
            (clan_id,))
        for vk_id, code in await cur.fetchall():
            if int(vk_id) in members:
                members[int(vk_id)]["learned"].add(code)
        cur = await db.execute(
            "SELECT b.vk_id, b.code FROM banners b"
            " JOIN clan_members m ON m.vk_id = b.vk_id WHERE m.clan_id = ?",
            (clan_id,))
        for vk_id, code in await cur.fetchall():
            if int(vk_id) in members:
                members[int(vk_id)]["banners"].add(code)
    return list(members.values())


async def count_orphan_memberships(vk_id: int) -> int:
    """Сколько у родственника битых членств: ряды в clan_members, где клан
    (на который они ссылаются) уже удалён. Такие ряды роняли создание братчины
    из-за UNIQUE constraint failed: clan_members.vk_id."""
    async with _session() as db:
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
    async with _session() as db:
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
    async with _session() as db:
        cur = await db.execute(
            "DELETE FROM clan_members"
            " WHERE NOT EXISTS (SELECT 1 FROM clans c WHERE c.id = clan_members.clan_id)"
        )
        await db.commit()
        return cur.rowcount or 0


async def clan_store_room(clan_id: int, res: dict) -> dict:
    """Сколько ещё влезет в казну по каждому ресурсу.

    Потолок один на все ресурсы (`game.keep.clan_store_cap`): вместимость
    кладовой без склада 20 000 каждого, со складом — больше.
    """
    from game.keep import clan_store_cap

    res = {r: int(v) for r, v in (res or {}).items() if int(v) > 0}
    clan = await get_clan(int(clan_id))
    if not res or clan is None:
        return {}
    clan = dict(clan)
    cap = clan_store_cap(await get_keep_built(int(clan_id)))
    return {r: max(0, cap - int(clan.get(r) or 0)) for r in res}


async def clan_receive(clan_id: int, res: dict) -> dict:
    """Кладёт добро в казну братчины, не переполняя её. Возвращает принятое.

    Потолок считает сама база (`MIN(столбец + ?, потолок)`) — иначе два каравана,
    пришедшие в один тик, перепрыгнули бы через него вдвоём. Сколько на самом
    деле легло — видно по остатку: лишнее не пропадает, а отдаётся тому, кто звал.
    """
    from game.keep import clan_store_cap
    from game.market import RESOURCE_NAMES

    res = {r: int(v) for r, v in (res or {}).items()
           if r in RESOURCE_NAMES and int(v) > 0}
    if not res:
        return {}
    cap = clan_store_cap(await get_keep_built(int(clan_id)))
    taken: dict = {}
    async with _session(isolation_level=None) as db:
        await db.execute("BEGIN IMMEDIATE")
        try:
            for r, v in res.items():
                cur = await db.execute(
                    "SELECT {0} FROM clans WHERE id = ?".format(r), (clan_id,))
                row = await cur.fetchone()
                if row is None:
                    continue
                fits = max(0, min(int(v), cap - int(row[0] or 0)))
                if fits <= 0:
                    continue
                await db.execute(
                    "UPDATE clans SET {0} = {0} + ? WHERE id = ?".format(r),
                    (fits, clan_id))
                taken[r] = fits
            await db.execute("COMMIT")
        except Exception:
            await db.execute("ROLLBACK")
            raise
    return taken


async def donate_to_clan(vk_id: int, clan_id: int, res: dict) -> dict:
    """Взнос игрока в казну братчины. Возвращает то, что казна приняла.

    Кладовая конечна: списываем ровно то, что в неё влезло, а остаток остаётся
    у игрока — добро не сгорает от того, что сундуки полны. Своё игрок отдаёт
    целиком, как и раньше: взнос больше, чем у него есть, отклоняется, а вот
    кладовая вправе принять меньше, чем он принёс.
    """
    player = await get_player(vk_id)
    if player is None:
        return {}
    res = {r: int(v) for r, v in (res or {}).items() if int(v) > 0}
    if not res or not all(int(player[r] or 0) >= v for r, v in res.items()):
        return {}
    room = await clan_store_room(clan_id, res)
    give = {r: min(v, int(room.get(r, 0))) for r, v in res.items()}
    give = {r: v for r, v in give.items() if v > 0}
    if not give:
        return {}
    if not await spend_resources(vk_id, give, kind="clan",
                                note="в казну братчины"):
        return {}
    taken = await clan_receive(clan_id, give)
    back = {r: v - int(taken.get(r, 0)) for r, v in give.items()
            if v - int(taken.get(r, 0)) > 0}
    if back:
        # Между проверкой места и записью казна могла наполниться: возвращаем.
        await apply_loot(vk_id, back, kind="clan", note="кладовая приняла не всё")
    return taken


async def loot_clan(clan_id: int, res: dict) -> dict:
    """Забирает из казны братчины, сколько в ней есть. Возвращает взятое.

    Штурм считает добычу по казне на момент боя, а между счётом и грабежом
    казна могла уйти на стройку. Поэтому списание идёт заявкой под замком, а
    что взять не удалось — то и не берётся: казна не уходит в минус, и добыча
    не берётся из воздуха.
    """
    from game.market import RESOURCE_NAMES
    res = {r: int(v) for r, v in (res or {}).items()
           if r in RESOURCE_NAMES and int(v) > 0}
    if not res:
        return {}
    taken: dict = {}
    async with _session(isolation_level=None) as db:
        await db.execute("BEGIN IMMEDIATE")
        try:
            for r, v in res.items():
                cur = await db.execute(
                    "UPDATE clans SET {0} = {0} - ? WHERE id = ? AND {0} >= ?".format(r),
                    (v, clan_id, v),
                )
                if cur.rowcount:
                    taken[r] = v
                    continue
                # Взяли меньше, чем просили: добираем остаток казны.
                cur = await db.execute("SELECT {0} FROM clans WHERE id = ?".format(r),
                                       (clan_id,))
                row = await cur.fetchone()
                left = int((row or [0])[0] or 0)
                if left > 0:
                    await db.execute(
                        "UPDATE clans SET {0} = 0 WHERE id = ? AND {0} = ?".format(r),
                        (clan_id, left),
                    )
                    taken[r] = left
            await db.execute("COMMIT")
        except Exception:
            await db.execute("ROLLBACK")
            raise
    return taken


async def clan_add_gift(clan_id: int, res: dict, vk_id: int | None = None,
                        note: str | None = None) -> dict:
    """Принимает дар в казну братчины: добро уже доехало, списывать нечего.

    Возвращает то, что не влезло в кладовую: дар списан у гостя ещё на отправке,
    и о потере ему нужно сказать словом, а не молчанием.
    """
    from game.market import RESOURCE_NAMES

    res = {r: int(v) for r, v in (res or {}).items()
           if r in RESOURCE_NAMES and int(v) > 0}
    if not res:
        return {}
    taken = await clan_receive(clan_id, res)
    for r, v in taken.items():
        await log_treasury(clan_id, "gift", vk_id, None, r, v, note)
    return {r: v - int(taken.get(r, 0)) for r, v in res.items()
            if v - int(taken.get(r, 0)) > 0}


async def clan_payout(clan_id: int, vk_id: int, res: dict) -> bool:
    """Выдаёт ресурсы из казны участнику. Возвращает False, если не хватает.

    Списание — заявка под замком (`BEGIN IMMEDIATE`) с условием `>= ?`: раньше
    остаток читался отдельно, а писался без проверки, и два распоряжения разом
    могли выдать одну и ту же казну дважды и увести её в минус.
    """
    from game.market import RESOURCE_NAMES
    res = {r: int(v) for r, v in (res or {}).items()
           if r in RESOURCE_NAMES and int(v) > 0}
    if not res:
        return False
    async with _session(isolation_level=None) as db:
        await db.execute("BEGIN IMMEDIATE")
        try:
            for r, v in res.items():
                cur = await db.execute(
                    "UPDATE clans SET {} = {} - ? WHERE id = ? AND {} >= ?".format(r, r, r),
                    (v, clan_id, v),
                )
                if cur.rowcount == 0:
                    await db.execute("ROLLBACK")
                    return False
            await db.execute("COMMIT")
        except Exception:
            await db.execute("ROLLBACK")
            raise
    # Из казны возвращается уже добытое серебро — славы за него второй раз нет.
    await apply_loot(vk_id, res, silver_is_earned=False, kind="clan",
                     note="выдача из казны братчины")
    return True


async def clan_spend_silver(clan_id: int, amount: int) -> bool:
    """Списывает серебро из казны (свитки для всей братчины).

    Заявка одним `UPDATE … WHERE silver >= ?`: два свитка разом не уйдут
    в минус — второй получит отказ.
    """
    async with _session() as db:
        cur = await db.execute(
            "UPDATE clans SET silver = silver - ? WHERE id = ? AND silver >= ?",
            (int(amount), clan_id, int(amount)),
        )
        await db.commit()
        return cur.rowcount > 0


async def log_treasury(clan_id: int, kind: str, vk_id: int | None = None,
                       target_vk_id: int | None = None, resource: str | None = None,
                       amount: int | None = None, note: str | None = None) -> None:
    """Запись в журнал казны: donate/payout/scroll/tithe."""
    async with _session() as db:
        await db.execute(
            "INSERT INTO clan_treasury_log (clan_id, ts, kind, vk_id, target_vk_id, resource, amount, note)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (clan_id, int(time.time()), kind, vk_id, target_vk_id, resource, amount, note),
        )
        await db.commit()


async def get_treasury_log(clan_id: int, limit: int = 30) -> list:
    """Последние операции казны с именами участников, новые первыми."""
    async with _session() as db:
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


async def prune_treasury_tithe(cutoff: int, apply: bool = True) -> int:
    """Старая десятина в журнале казны братчины — по сроку из `game.janitor`.

    Десятина — единственная запись журнала, которая пишется десятками в час
    (каждый род каждого грабежа — своя строка), а нужна только суточной сводке
    (`get_clan_tithe_days`). Вклады, выдачи и свитки не трогаются никогда: по
    ним считают, кто чем помог братчине. Без `apply` только считает.
    """
    async with _session() as db:
        if not apply:
            cur = await db.execute(
                "SELECT COUNT(*) FROM clan_treasury_log WHERE kind = 'tithe' AND ts < ?",
                (int(cutoff),),
            )
            row = await cur.fetchone()
            return int(row[0] or 0) if row else 0
        cur = await db.execute(
            "DELETE FROM clan_treasury_log WHERE kind = 'tithe' AND ts < ?",
            (int(cutoff),),
        )
        await db.commit()
        return int(cur.rowcount or 0)


async def get_treasury_ops(clan_id: int, limit: int = 30) -> list:
    """Журнал казны без десятины: вклады, выдачи и свитки — новые первыми.

    Десятина идёт отдельной сводкой по дням (`get_clan_tithe_days`): построчно
    она топила всё важное — каждый род каждого грабежа давал свою запись, и из
    тридцати строк журнала двадцать девять были ею.
    """
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT l.*, p1.name AS actor_name, p2.name AS target_name"
            " FROM clan_treasury_log l"
            " LEFT JOIN players p1 ON p1.vk_id = l.vk_id"
            " LEFT JOIN players p2 ON p2.vk_id = l.target_vk_id"
            " WHERE l.clan_id = ? AND l.kind <> 'tithe'"
            " ORDER BY l.id DESC LIMIT ?",
            (clan_id, limit),
        )
        return [dict(r) for r in await cur.fetchall()]


async def get_clan_tithe_days(clan_id: int, days: int = 7) -> list:
    """Десятина казны, свёрнутая по дням: день, игрок, род, сколько принёс.

    Считает саму базу, а не экран: за месяц одна только десятина дала тысячи
    записей, и тащить их в память, чтобы сложить, незачем.
    """
    since = int(time.time()) - max(1, int(days)) * 86400
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT l.vk_id AS vk_id, l.resource AS resource,"
            " SUM(l.amount) AS total, MAX(l.ts) AS last_ts,"
            " date(l.ts, 'unixepoch', 'localtime') AS day, p.name AS actor_name"
            " FROM clan_treasury_log l"
            " LEFT JOIN players p ON p.vk_id = l.vk_id"
            " WHERE l.clan_id = ? AND l.kind = 'tithe' AND l.ts >= ?"
            " GROUP BY day, l.vk_id, l.resource"
            " ORDER BY day DESC, total DESC",
            (clan_id, since),
        )
        return [dict(r) for r in await cur.fetchall()]


async def disband_clan(clan_id: int) -> None:
    async with _session() as db:
        await db.execute("DELETE FROM clan_members WHERE clan_id = ?", (clan_id,))
        await db.execute("DELETE FROM clan_diplomacy WHERE clan_a = ? OR clan_b = ?", (clan_id, clan_id))
        # Крепость братчины уходит вместе с братчиной: иначе на карте остаётся
        # клетка, которую никто не может ни занять, ни снести.
        await db.execute("DELETE FROM clan_keeps WHERE clan_id = ?", (clan_id,))
        await db.execute("DELETE FROM clan_keep_contrib WHERE clan_id = ?", (clan_id,))
        await db.execute("DELETE FROM clan_keep_techs WHERE clan_id = ?", (clan_id,))
        await db.execute("DELETE FROM clan_keep_built WHERE clan_id = ?", (clan_id,))
        await db.execute("DELETE FROM clans WHERE id = ?", (clan_id,))
        await db.commit()


# --- Замок братчины (game.keep) ---


async def apply_robbery_loot(vk_id: int, loot: dict, kind: str = "loot",
                             note: str = "") -> tuple:
    """Начисляет добычу игроку: 10% уходит в казну его братчины.

    Возвращает пару: что ушло в казну и что не влезло в амбары (пустые
    словари, если братчины нет / всё влезло). Налог снимается только с
    грабежа — рефанды, квесты и караваны идут через apply_loot без десятины.
    Остаток нужен вести: иначе игрок читает «сдал на склад» про добро,
    которого на складе нет, и ищет его в журнале.
    """
    if not loot:
        return {}, {}
    clan = await get_member_clan(vk_id)
    if not clan:
        return {}, await apply_loot(vk_id, loot, kind=kind, note=note)
    tithe = {}
    remainder = {}
    for r, v in loot.items():
        if r not in ("gold", "wood", "grain", "stone", "iron", "silver"):
            remainder[r] = v
            continue
        t = int(v) // 10
        tithe[r] = t if t > 0 else 0
        remainder[r] = v - tithe[r]
    taken = {}
    if any(tithe.values()):
        tithe = {r: v for r, v in tithe.items() if v > 0}
        taken = await clan_receive(clan["id"], tithe)
        for r, v in taken.items():
            await log_treasury(clan["id"], "tithe", vk_id, None, r, v)
        # Кладовая полна — десятина остаётся добытчику: она уже вычтена из
        # добычи, и пропадать ей негде.
        for r, v in tithe.items():
            left = v - int(taken.get(r, 0))
            if left > 0:
                remainder[r] = remainder.get(r, 0) + left
        # В журнале игрока десятина — отдельная пропажа со своим именем:
        # иначе из добычи «пропадало» бы то, что ушло в общий сундук.
        if taken:
            await log_res(vk_id, "tithe",
                          {r: -int(v) for r, v in taken.items()},
                          "в казну братчины «{}»".format(clan["name"]))
    left = await apply_loot(vk_id, remainder, kind=kind, note=note)
    return taken, left
