# -*- coding: utf-8 -*-
"""
Науки: очередь исследований и учёные степени.

Вынесено из db_queries.py; db.py остаётся фасадом.
"""
import aiosqlite


from db_core import _session  # noqa: F401 — соединения живут в ядре

from db_common import log_res


async def learn_science(vk_id: int, code: str) -> None:
    async with _session() as db:
        await db.execute("INSERT OR IGNORE INTO sciences (vk_id, code) VALUES (?, ?)", (vk_id, code))
        await db.commit()


async def get_research(vk_id: int):
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM researches WHERE vk_id = ?", (vk_id,))
        row = await cur.fetchone()
        return dict(row) if row else None


# Очередь исследования одна на игрока: заявка её занимает, но не переписывает.
_TAKE_RESEARCH = (
    "INSERT INTO researches (vk_id, code, ready_at) VALUES (?, ?, ?)"
    " ON CONFLICT(vk_id) DO NOTHING RETURNING vk_id"
)


_TAKE_RESEARCH = (
    "INSERT INTO researches (vk_id, code, ready_at) VALUES (?, ?, ?)"
    " ON CONFLICT(vk_id) DO NOTHING RETURNING vk_id"
)


async def start_research(vk_id: int, code: str, ready_at: int) -> bool:
    """Ставит исследование напрямую, мимо оплаты (пересев базы, тесты).

    Вернулось False — очередь у игрока уже занята: заявка не переписывает
    идущее исследование. Боевой путь — `begin_research`, там же и оплата.
    """
    async with _session() as db:
        cur = await db.execute(_TAKE_RESEARCH, (int(vk_id), code, int(ready_at)))
        taken = await cur.fetchone() is not None
        await db.commit()
    return taken


async def begin_research(vk_id: int, code: str, sp: int, cost: dict | None,
                         ready_at: int) -> str:
    """Начало исследования одной заявкой: место в очереди, очки, добро.

    Исход: ``ok``, ``busy`` (очередь занята), ``learned`` (наука уже изучена),
    ``poor_points`` (не хватает очков науки), ``poor_resources`` (не хватает
    добра — очки возвращаются вместе с заявкой).

    Раньше экран сперва читал очередь, потом платил и только затем писал:
    два нажатия разом оплачивали две науки, а запись оставалась одна — очки
    и добро за вторую пропадали. Теперь платит тот, кто взял очередь,
    а проигравший гонку не платит вовсе.
    """
    from game.sciences import SCIENCE_BY_CODE

    vk_id = int(vk_id)
    sp = max(0, int(sp))
    cost = {res: int(v) for res, v in (cost or {}).items() if int(v)}
    async with _session() as db:
        await db.execute("BEGIN IMMEDIATE")
        try:
            cur = await db.execute(
                "SELECT 1 FROM sciences WHERE vk_id = ? AND code = ?", (vk_id, code))
            if await cur.fetchone() is not None:
                await db.rollback()
                return "learned"
            cur = await db.execute(_TAKE_RESEARCH, (vk_id, code, int(ready_at)))
            if await cur.fetchone() is None:
                await db.rollback()
                return "busy"
            if sp:
                cur = await db.execute(
                    "UPDATE players SET science_points = science_points - ?"
                    " WHERE vk_id = ? AND science_points >= ?",
                    (sp, vk_id, sp),
                )
                if cur.rowcount == 0:
                    await db.rollback()
                    return "poor_points"
            if cost:
                sets = ", ".join(f"{res} = {res} - ?" for res in cost)
                where = " AND ".join(f"{res} >= ?" for res in cost)
                cur = await db.execute(
                    f"UPDATE players SET {sets} WHERE vk_id = ? AND {where}",
                    [*cost.values(), vk_id, *cost.values()],
                )
                if cur.rowcount == 0:
                    await db.rollback()
                    return "poor_resources"
            await db.commit()
        except Exception:
            await db.rollback()
            raise
    if cost:
        sci = SCIENCE_BY_CODE.get(code)
        note = "изучение «{}»".format(sci.title) if sci else "исследование"
        await log_res(vk_id, "science", {res: -v for res, v in cost.items()}, note)
    return "ok"


async def finish_researches_due(now: int, vk_id: int | None = None) -> list:
    """Завершает созревшие исследования. Возвращает [(vk_id, code)].

    Исследование забирается заявкой (`DELETE … RETURNING`): его закрывают двое —
    задачник и ленивый тик игрока, — а награда выдаётся по возвращённому списку,
    так что дважды она не достанется.
    """
    out = []
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        if vk_id is not None:
            cur = await db.execute(
                "DELETE FROM researches WHERE ready_at <= ? AND vk_id = ?"
                " RETURNING vk_id, code", (now, vk_id))
        else:
            cur = await db.execute(
                "DELETE FROM researches WHERE ready_at <= ? RETURNING vk_id, code",
                (now,))
        rows = [dict(r) for r in await cur.fetchall()]
        for r in rows:
            # Науку пишем тем же соединением. Отдельный вызов learn_science
            # открывал второе соединение и упирался в блокировку записи,
            # которую держало это, — «database is locked» ровно через таймаут,
            # да ещё и стопорило на это время чужие свипы.
            await db.execute(
                "INSERT OR IGNORE INTO sciences (vk_id, code) VALUES (?, ?)",
                (r["vk_id"], r["code"]),
            )
            out.append((r["vk_id"], r["code"]))
        await db.commit()
    return out


async def get_science_owners(code: str) -> list:
    """Кто в мире изучил науку с таким кодом — vk_id списком.

    Нужно там, где наука одного игрока касается чужих дел (например «Мыто»
    смотрит на владельцев земли вдоль дороги, а не на всех игроков).
    """
    async with _session() as db:
        cur = await db.execute("SELECT vk_id FROM sciences WHERE code = ?", (code,))
        return [int(r[0]) for r in await cur.fetchall()]


async def add_science_points(vk_id: int, delta: float) -> None:
    # Держим полную точность: round(..., 1) обнулял набегающие за короткие
    # тики доли очка, и наука у активных игроков "стояла на месте".
    async with _session() as db:
        await db.execute(
            "UPDATE players SET science_points = science_points + ? WHERE vk_id = ?",
            (delta, vk_id),
        )
        await db.commit()


async def spend_science_points(vk_id: int, amount: int) -> bool:
    async with _session() as db:
        cur = await db.execute(
            "UPDATE players SET science_points = science_points - ?"
            " WHERE vk_id = ? AND science_points >= ?",
            (amount, vk_id, amount),
        )
        await db.commit()
        return cur.rowcount > 0
