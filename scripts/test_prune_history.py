# -*- coding: utf-8 -*-
"""Retention уведомлений и вести битв: старше квартала — уходит, свежее остаётся."""
import asyncio
import os
import sqlite3
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import db


async def main():
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "prune_history.db")
    await db.init_db()
    await db.create_player(601, "Тест", "polyane")
    now = 2_000_000_000
    old = now - 100 * 24 * 3600   # старше 90 дней
    fresh = now - 10 * 24 * 3600  # в пределах квартала
    conn = sqlite3.connect(db.DB_PATH)
    conn.executemany(
        "INSERT INTO notifications (vk_id, text, created_at) VALUES (601, ?, ?)",
        [("old note", old), ("fresh note", fresh)],
    )
    conn.executemany(
        "INSERT INTO battle_history (vk_id, kind, title, result, full_text, created_at)"
        " VALUES (601, 'pvp', ?, '', '', ?)",
        [("Старый бой", old), ("Свежий бой", fresh)],
    )
    conn.commit()
    conn.close()

    gone_notes = await db.prune_notifications(now - 90 * 24 * 3600)
    gone_battles = await db.prune_battle_history(now - 90 * 24 * 3600)
    conn = sqlite3.connect(db.DB_PATH)
    notes = [r[0] for r in conn.execute("SELECT text FROM notifications").fetchall()]
    battles = [r[0] for r in conn.execute("SELECT title FROM battle_history").fetchall()]
    conn.close()
    await db.close_sessions()
    assert (gone_notes, gone_battles) == (1, 1), (gone_notes, gone_battles)
    assert notes == ["fresh note"], notes
    assert battles == ["Свежий бой"], battles
    print("Сроки уведомлений и вести битв: OK")


if __name__ == "__main__":
    asyncio.run(main())
