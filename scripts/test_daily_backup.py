# -*- coding: utf-8 -*-
"""Ежедневный бэкап БД: раз в сутки в заданный час + свежий снимок при старте.

Проверяем расписание (_backup_due), что бэкап реально создаётся через
backup_to (безопасная копия при работающем боте) и что старые копии
обрезаются до BACKUP_KEEP.
"""
import asyncio
import os
import sqlite3
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import db
from game import sweepers as gs


def test_backup_due():
    # Уже бэкапили сегодня — не повторяем.
    assert not gs._backup_due(time.localtime(), True, False)
    assert not gs._backup_due(time.localtime(), True, True)
    # Первый запуск бота без сегодняшнего снимка — делаем сразу.
    assert gs._backup_due(time.localtime(), False, True)
    # Расписание: только в час BACKUP_HOUR (первые 15 минут), не каждый проход.
    due_hour = time.struct_time((2026, 9, 5, gs.BACKUP_HOUR, 5, 0, 5, 248, 0))
    assert gs._backup_due(due_hour, False, False)
    not_due_hour = time.struct_time((2026, 9, 5, (gs.BACKUP_HOUR + 1) % 24, 5, 0, 5, 248, 0))
    assert not gs._backup_due(not_due_hour, False, False)
    # 16-я минута часа — уже мимо окна, не дублируем.
    late = time.struct_time((2026, 9, 5, gs.BACKUP_HOUR, 16, 0, 5, 248, 0))
    assert not gs._backup_due(late, False, False)
    print("1. расписание бэкапа: OK")


def test_prune_keeps_last():
    d = Path(tempfile.mkdtemp())
    for i in range(40):
        (d / f"game_202609{1 + i // 31:02d}_{i:02d}00.db").write_bytes(b"x")
    gs._prune_backups(d, keep=30)
    left = sorted(d.glob("game_*.db"))
    assert len(left) == 30, len(left)
    print("2. прунинг до 30 копий: OK")


async def _run_backup_once(tmp_backup: Path) -> list:
    """Один проход backup_sweeper с реальной БД, время ускорено."""
    original_sleep = asyncio.sleep

    async def _fast_sleep(*_a, **_k):
        await original_sleep(0.01)

    old_dir = gs.BACKUP_DIR
    gs.BACKUP_DIR = tmp_backup
    asyncio.sleep = _fast_sleep
    task = None
    try:
        task = asyncio.create_task(gs.backup_sweeper())
        for _ in range(50):
            files = sorted(tmp_backup.glob("game_*.db"))
            if files:
                break
            await original_sleep(0.05)
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        return sorted(tmp_backup.glob("game_*.db"))
    finally:
        gs.BACKUP_DIR = old_dir
        asyncio.sleep = original_sleep
        if task and not task.done():
            task.cancel()


def test_backup_creates_real_copy():
    async def run():
        db.DB_PATH = os.path.join(tempfile.mkdtemp(), "backup_test.db")
        await db.init_db()
        await db.create_player(501, "Тест", "polyane")
        tmp_backup = Path(tempfile.mkdtemp())

        files = await _run_backup_once(tmp_backup)
        assert files, "бэкап не создан"
        # Копия читается и содержит данные игрока.
        conn = sqlite3.connect(files[0])
        cnt = conn.execute("SELECT COUNT(*) FROM players WHERE vk_id=501").fetchone()[0]
        intact = conn.execute("PRAGMA integrity_check").fetchone()[0]
        conn.close()
        assert cnt == 1, cnt
        assert intact == "ok", intact
        print("3. бэкап создан и читается:", files[0].name)

        # Повторный запуск в тот же день не плодит копии (has_today = True).
        files2 = await _run_backup_once(tmp_backup)
        assert len(files2) == len(files), (len(files2), len(files))
        print("4. повторный запуск в тот же день не дублирует: OK")
    asyncio.run(run())


if __name__ == "__main__":
    test_backup_due()
    test_prune_keeps_last()
    test_backup_creates_real_copy()
    print("\nТЕСТ ЕЖЕДНЕВНОГО БЭКАПА ПРОЙДЕН")