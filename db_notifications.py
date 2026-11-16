# -*- coding: utf-8 -*-
"""
Уведомления, история игрока и глушение известий.

Вынесено из db_queries.py; db.py остаётся фасадом.
"""
import time
import aiosqlite


from db_core import _session  # noqa: F401 — соединения живут в ядре


async def get_notify_mute(vk_id: int) -> int:
    """До какого времени VK не принимает сообщения этому игроку (0 — принимает)."""
    async with _session() as db:
        cur = await db.execute("SELECT until FROM notify_mutes WHERE vk_id = ?", (vk_id,))
        row = await cur.fetchone()
    return int(row[0]) if row else 0


async def set_notify_mute(vk_id: int, until: int, note: str = "") -> None:
    """Запомнить отказ VK: пока срок не истёк, в чат этому игроку не пишем."""
    async with _session() as db:
        await db.execute(
            "INSERT INTO notify_mutes (vk_id, until, note) VALUES (?, ?, ?)"
            " ON CONFLICT(vk_id) DO UPDATE SET until = excluded.until, note = excluded.note",
            (vk_id, int(until), (note or "")[:200]),
        )
        await db.commit()


async def clear_notify_mute(vk_id: int) -> bool:
    """Игрок написал сам: снимаем молчание, чтобы бот попробовал снова."""
    async with _session() as db:
        cur = await db.execute("DELETE FROM notify_mutes WHERE vk_id = ?", (vk_id,))
        await db.commit()
        return bool(cur.rowcount)


async def purge_expired_notify_mutes(now: int) -> int:
    """Убирает истёкшее молчание, чтобы таблица не росла без надобности."""
    async with _session() as db:
        cur = await db.execute("DELETE FROM notify_mutes WHERE until <= ?", (int(now),))
        await db.commit()
        return cur.rowcount or 0


async def add_notification(vk_id: int, text: str) -> int:
    async with _session() as db:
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


async def get_digest(vk_id: int, digest: str, since: int) -> dict | None:
    """Последняя свёрнутая весть этого вида за срок (None — свёртки нет)."""
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT * FROM notifications WHERE vk_id = ? AND digest = ?"
            " AND created_at >= ? ORDER BY id DESC LIMIT 1",
            (int(vk_id), digest, int(since)))
        row = await cur.fetchone()
        return dict(row) if row else None


async def save_digest(vk_id: int, digest: str, text: str, payload: str,
                      row_id: int | None = None) -> int:
    """Записать свёрнутую весть дня: обновить прежнюю строку или завести новую.

    Строка одна на вид и день: новый случай того же вида не плодит запись,
    а поднимает прежнюю наверх (`created_at`) и снова делает её непрочитанной.
    """
    now = int(time.time())
    async with _session() as db:
        if row_id:
            await db.execute(
                "UPDATE notifications SET text = ?, digest_json = ?,"
                " created_at = ?, is_read = 0 WHERE id = ?",
                (text, payload, now, int(row_id)))
            await db.commit()
            return int(row_id)
        cur = await db.execute(
            "INSERT INTO notifications (vk_id, text, created_at, digest, digest_json)"
            " VALUES (?, ?, ?, ?, ?)", (int(vk_id), text, now, digest, payload))
        await db.execute(
            "DELETE FROM notifications WHERE vk_id = ? AND id NOT IN "
            "(SELECT id FROM notifications WHERE vk_id = ? ORDER BY id DESC LIMIT 100)",
            (int(vk_id), int(vk_id)),
        )
        await db.commit()
        return int(cur.lastrowid)


async def get_notifications(vk_id: int, limit: int = 20) -> list:
    limit = max(1, min(limit, 100))
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            # Свёрнутая весть дня обновляется на месте, поэтому порядок — по
            # времени правки, а не по id: иначе утренняя сводка висела бы
            # в середине списка, хотя в ней весь сегодняшний вечер.
            "SELECT * FROM notifications WHERE vk_id = ?"
            " ORDER BY created_at DESC, id DESC LIMIT ?",
            (vk_id, limit),
        )
        return [dict(row) for row in await cur.fetchall()]


async def mark_notifications_read(vk_id: int) -> None:
    async with _session() as db:
        await db.execute("UPDATE notifications SET is_read = 1 WHERE vk_id = ?", (vk_id,))
        await db.commit()


async def unread_notifications_count(vk_id: int) -> int:
    async with _session() as db:
        cur = await db.execute(
            "SELECT COUNT(*) FROM notifications WHERE vk_id = ? AND is_read = 0", (vk_id,)
        )
        return (await cur.fetchone())[0]


async def clear_notifications(vk_id: int) -> None:
    """Очищает известия (уведомления) игрока."""
    async with _session() as db:
        await db.execute("DELETE FROM notifications WHERE vk_id = ?", (vk_id,))
        await db.commit()


async def clear_history(vk_id: int) -> None:
    """Очищает летопись (записи о боях, походах и экспедициях) игрока."""
    async with _session() as db:
        await db.execute("DELETE FROM battle_history WHERE vk_id = ?", (vk_id,))
        await db.commit()


async def add_history(vk_id: int, kind: str, icon: str, title: str, result: str = "",
                      full: str = "") -> int:
    """Запись в летопись боёв и походов игрока. Возвращает id записи.

    full — полный текст отчёта (показывается в «Вестях» и по кнопке
    «📜 Полный отчёт» из уведомления); result — краткое резюме.
    """
    async with _session() as db:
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
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT * FROM battle_history WHERE vk_id = ? ORDER BY id DESC LIMIT ?",
            (vk_id, limit),
        )
        return [dict(row) for row in await cur.fetchall()]


async def get_history_entry(entry_id: int, vk_id: int) -> dict | None:
    """Одна запись летописи по id (только своя)."""
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT * FROM battle_history WHERE id = ? AND vk_id = ?",
            (entry_id, vk_id),
        )
        row = await cur.fetchone()
        return dict(row) if row else None


async def prune_notifications(cutoff: int) -> int:
    """Убрать старые уведомления. Прочитанность для уборки не важна:
    возраст решает уборщик, а не память."""
    async with _session() as db:
        cur = await db.execute("DELETE FROM notifications WHERE created_at < ?", (int(cutoff),))
        await db.commit()
        return int(cur.rowcount or 0)


async def prune_battle_history(cutoff: int) -> int:
    """Убрать старые записи вести битв. Возраст решает уборщик, а не память."""
    async with _session() as db:
        cur = await db.execute("DELETE FROM battle_history WHERE created_at < ?", (int(cutoff),))
        await db.commit()
        return int(cur.rowcount or 0)
