# -*- coding: utf-8 -*-
"""
Войско, найм и стройки города.

Вынесено из db_queries.py; db.py остаётся фасадом.
"""
import time
import aiosqlite


from db_core import _session  # noqa: F401 — соединения живут в ядре


async def start_construction(vk_id: int, code: str, target_level: int, ready_at: int) -> bool:
    """Ставит стройку заявкой. False — здание уже строится (или строилось).

    UPSERT с условием: строка берётся только если у неё нет ни стройки, ни
    цели. Игрока ведут два пути — кнопка «Улучшить» и короткая команда, —
    и раньше второе нажатие оплачивало стройку ещё раз, а срок первой молча
    затирало. Теперь заявки две, а стройка одна: проигравший получает отказ.
    """
    async with _session() as db:
        cur = await db.execute(
            "INSERT INTO buildings (vk_id, code, level, target_level, ready_at)"
            " VALUES (?, ?, 0, ?, ?)"
            " ON CONFLICT(vk_id, code) DO UPDATE SET target_level = ?, ready_at = ?"
            " WHERE buildings.target_level IS NULL AND buildings.ready_at IS NULL",
            (vk_id, code, target_level, ready_at, target_level, ready_at),
        )
        await db.commit()
        return cur.rowcount > 0


async def release_construction(vk_id: int, code: str) -> None:
    """Отпускает заявку на стройку, если ресурсы за неё не дошли.

    Стройка ставится заявкой ДО списания: не хватило казны — заявку снимаем,
    иначе здание осталось бы «в стройке», за которую никто не платил.
    Строка без уровня и цели просто уходит, чтобы не оставлять пустышку.
    """
    async with _session() as db:
        await db.execute(
            "UPDATE buildings SET target_level = NULL, ready_at = NULL"
            " WHERE vk_id = ? AND code = ?",
            (vk_id, code),
        )
        await db.execute(
            "DELETE FROM buildings WHERE vk_id = ? AND code = ? AND level = 0",
            (vk_id, code),
        )
        await db.commit()


async def finish_constructions(vk_id: int, now: int) -> list:
    """Завершает все постройки со истёкшим сроком. Возвращает список кодов.

    Строка берётся заявкой (`UPDATE … RETURNING`): игрока ведут два пути —
    ленивый тик на каждое сообщение (`game/tick`) и сам экран стройки
    (`screens/construction`), — и раньше оба успевали прочитать одну постройку,
    а потом доложить о ней дважды.
    """
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "UPDATE buildings SET level = target_level, target_level = NULL, ready_at = NULL"
            " WHERE vk_id = ? AND ready_at IS NOT NULL AND ready_at <= ?"
            " RETURNING code",
            (vk_id, now),
        )
        done = [r["code"] for r in await cur.fetchall()]
        await db.commit()
    return done


async def get_army(vk_id: int) -> dict:
    async with _session() as db:
        cur = await db.execute(
            "SELECT slot, count FROM armies WHERE vk_id = ? AND count > 0", (vk_id,)
        )
        return {row[0]: row[1] for row in await cur.fetchall()}


async def get_all_armies() -> dict:
    """Армии всех игроков сразу: {vk_id: {slot: count}} (только count > 0)."""
    async with _session() as db:
        cur = await db.execute(
            "SELECT vk_id, slot, count FROM armies WHERE count > 0"
        )
        out: dict = {}
        for vk_id, slot, count in await cur.fetchall():
            out.setdefault(int(vk_id), {})[slot] = count
        return out


async def add_army(vk_id: int, slot: str, delta: int) -> None:
    from game.units import UNIT_BY_CODE
    # Юнит мог быть удалён из игры (например, «Уникальное войско»). 
    # Такие слоты не создаём и не возвращаем, чтобы старые данные не ломали тики.
    if slot not in UNIT_BY_CODE:
        return
    async with _session() as db:
        await db.execute(
            "INSERT INTO armies (vk_id, slot, count) VALUES (?, ?, MAX(0, ?))"
            " ON CONFLICT(vk_id, slot) DO UPDATE SET count = MAX(0, count + ?)",
            (vk_id, slot, delta, delta),
        )
        await db.commit()


async def add_army_multi(vk_id: int, deltas: dict) -> None:
    """Меняет несколько родов войск одной транзакцией (списать/вернуть отряд)."""
    from game.units import UNIT_BY_CODE
    clean = {s: int(d) for s, d in (deltas or {}).items() if s in UNIT_BY_CODE and d}
    if not clean:
        return
    async with _session() as db:
        for slot, delta in clean.items():
            await db.execute(
                "INSERT INTO armies (vk_id, slot, count) VALUES (?, ?, MAX(0, ?))"
                " ON CONFLICT(vk_id, slot) DO UPDATE SET count = MAX(0, count + ?)",
                (vk_id, slot, delta, delta),
            )
        await db.commit()


async def set_army(vk_id: int, army: dict) -> None:
    async with _session() as db:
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
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT * FROM trainings WHERE vk_id = ? ORDER BY ready_at", (vk_id,))
        rows = await cur.fetchall()
        return [dict(r) for r in rows]


async def count_active_trainings(vk_id: int) -> int:
    async with _session() as db:
        cur = await db.execute(
            "SELECT COUNT(*) AS c FROM trainings WHERE vk_id = ?", (vk_id,))
        row = await cur.fetchone()
        return int(row[0])


async def start_training(vk_id: int, slot: str, count: int, ready_at: int,
                         limit: int | None = None) -> bool:
    """Начинает найм. При заданном `limit` очередь берётся заявкой.

    Число занятых очередей и вставка — под одним замком (`BEGIN IMMEDIATE`):
    раньше лимит читался отдельным запросом, а очередь вставлялась после
    списания ресурсов, поэтому два нажатия разом открывали очередей больше,
    чем даёт «Войсковая выучка». Без `limit` — прежнее поведение (служебные
    пути и проверки).
    """
    if limit is None:
        async with _session() as db:
            await db.execute(
                "INSERT INTO trainings (vk_id, slot, count, ready_at) VALUES (?, ?, ?, ?)",
                (vk_id, slot, count, ready_at),
            )
            await db.commit()
        return True
    async with _session(isolation_level=None) as db:
        await db.execute("BEGIN IMMEDIATE")
        try:
            cur = await db.execute(
                "SELECT COUNT(*) FROM trainings WHERE vk_id = ?", (vk_id,))
            if (await cur.fetchone())[0] >= limit:
                await db.execute("ROLLBACK")
                return False
            await db.execute(
                "INSERT INTO trainings (vk_id, slot, count, ready_at) VALUES (?, ?, ?, ?)",
                (vk_id, slot, count, ready_at),
            )
            await db.execute("COMMIT")
        except Exception:
            await db.execute("ROLLBACK")
            raise
    return True


async def finish_trainings_due(now: int) -> list:
    """Завершает все созревшие наймы. Возвращает [(vk_id, slot, count)].

    Найм забирается заявкой (`DELETE … RETURNING`), и войско начисляется
    только по забранной строке: два прохода задачника (или второй экземпляр
    бота) не выдадут один найм дважды.
    """
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "DELETE FROM trainings WHERE ready_at <= ?"
            " RETURNING vk_id, slot, count", (now,))
        rows = [dict(r) for r in await cur.fetchall()]
        for r in rows:
            await db.execute(
                "INSERT INTO armies (vk_id, slot, count) VALUES (?, ?, ?)"
                " ON CONFLICT(vk_id, slot) DO UPDATE SET count = count + ?",
                (r["vk_id"], r["slot"], r["count"], r["count"]),
            )
        await db.commit()
    return [(r["vk_id"], r["slot"], r["count"]) for r in rows]


async def finish_buildings_due(now: int) -> dict:
    """Глобальное завершение строек. Возвращает {vk_id: [codes]}.

    Заявка одна на строку (`UPDATE … RETURNING`): второй проход задачника
    вернёт пусто и не доложит об одной постройке дважды.
    """
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "UPDATE buildings SET level = target_level, target_level = NULL, ready_at = NULL"
            " WHERE ready_at IS NOT NULL AND ready_at <= ?"
            " RETURNING vk_id, code",
            (now,),
        )
        result = {}
        for r in await cur.fetchall():
            result.setdefault(r["vk_id"], []).append(r["code"])
        await db.commit()
    return result


async def speed_up_construction(vk_id: int, code: str) -> bool:
    """Срок стройки — на сейчас. Возвращает False, если стройки нет."""
    async with _session() as db:
        cur = await db.execute(
            "UPDATE buildings SET ready_at = ?"
            " WHERE vk_id = ? AND code = ? AND ready_at IS NOT NULL",
            (int(time.time()), vk_id, code),
        )
        await db.commit()
        return cur.rowcount > 0


async def apply_losses(vk_id: int, losses: dict) -> None:
    for slot, lost in losses.items():
        army = await get_army(vk_id)
        if army.get(slot):
            await add_army(vk_id, slot, -min(lost, army[slot]))
