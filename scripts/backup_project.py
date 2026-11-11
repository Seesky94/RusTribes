"""Полный снапшот проекта: код + БД + .env, из которого всё восстанавливается.

Запуск (из корня проекта, где лежит main.py):
    python scripts/backup_project.py

Создаёт backups/snapshot_<дата_время>/:
  - код и конфиги (main.py, db.py, config.py, requirements.txt, game/, scripts/…)
  - .env.example (шаблон окружения; настоящий .env с токеном в снапшот открытым текстом не кладём)
  - data/game.db — безопасная копия через sqlite backup (не рвёт живую БД)
  - RESTORE.txt с инструкцией по восстановлению

Хранятся последние KEEP_LAST снапшотов, старые удаляются.
"""
import asyncio
import shutil
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
SNAPSHOTS_DIR = ROOT / "backups" / "snapshots"
KEEP_LAST = 20

CODE_FILES = ["main.py", "db.py", "db_core.py", "db_schema.py", "db_queries.py", "db_common.py", "db_notifications.py", "db_army.py", "db_sciences.py", "db_expeditions.py", "db_market.py", "db_estates.py", "db_world.py", "db_marches.py", "db_clans.py", "db_keep.py", "db_meta.py", "db_garrisons.py", "db_rallies.py", "db_patrol.py", "config.py", "requirements.txt", "requirements.lock", "README.md", "runtime.py", ".env.example"]
CODE_DIRS = ["game", "scripts", "screens", "docs"]


async def snapshot_db(dest: Path) -> None:
    """Копия живой БД через sqlite backup — безопасно при запущенном боте."""
    import db
    original = db.DB_PATH
    try:
        dest.parent.mkdir(parents=True, exist_ok=True)
        await db.backup_to(str(dest))
    except Exception:
        # Если модуль не инициализирован (например, DB_PATH не установлен),
        # делаем обычную копию файла БД.
        src = ROOT / "data" / "game.db"
        if src.exists():
            shutil.copy2(src, dest)


def make_snapshot() -> Path:
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    snap = SNAPSHOTS_DIR / f"snapshot_{stamp}"
    snap.mkdir(parents=True, exist_ok=True)

    for name in CODE_FILES:
        src = ROOT / name
        if src.exists():
            shutil.copy2(src, snap / name)

    for d in CODE_DIRS:
        src = ROOT / d
        if src.is_dir():
            shutil.copytree(src, snap / d, ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "logs"))

    db_dir = snap / "data"
    db_dir.mkdir(parents=True, exist_ok=True)
    asyncio.run(snapshot_db(db_dir / "game.db"))

    (snap / "RESTORE.txt").write_text(
        "ВОССТАНОВЛЕНИЕ ПРОЕКТА ИЗ ЭТОГО СНАПШОТА\n"
        "=========================================\n"
        "1. Останови бота (закрой процесс python main.py).\n"
        "2. Скопируй папку проекта в резервное место, чтобы не потерять текущее состояние.\n"
        "3. Верни файлы из этого снапшота на место:\n"
        "   - main.py, db.py, db_core.py, db_schema.py, db_queries.py, config.py, requirements.txt, requirements.lock, README.md — в корень проекта\n"
        "   - .env.example — в корень проекта\n"
        "   - создать .env из .env.example и заполнить VK_TOKEN, VK_GROUP_ID, MY_RPG_OWNER\n"
        "   - game/, scripts/, docs/ — в корень проекта (слить поверх)\n"
        "   - data/game.db — в data/\n"
        "4. Запусти бота: python main.py\n",
        encoding="utf-8",
    )

    # Чистим старые снапшоты.
    old = sorted(SNAPSHOTS_DIR.glob("snapshot_*"))
    for stale in old[:-KEEP_LAST]:
        shutil.rmtree(stale, ignore_errors=True)

    return snap


if __name__ == "__main__":
    snap = make_snapshot()
    print(f"Снапшот создан: {snap}")
    print(f"Размер: {sum(f.stat().st_size for f in snap.rglob('*') if f.is_file()) / 1024:.0f} КБ")
    print("Инструкция по восстановлению: " + str(snap / "RESTORE.txt"))
