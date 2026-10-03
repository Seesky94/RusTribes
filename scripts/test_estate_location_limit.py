import asyncio
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import db


async def main():
    old = db.DB_PATH
    with tempfile.TemporaryDirectory() as td:
        db.DB_PATH = str(Path(td) / "test.db")
        import aiosqlite
        async with aiosqlite.connect(db.DB_PATH) as conn:
            await conn.execute("CREATE TABLE estates (id INTEGER PRIMARY KEY, vk_id INTEGER, type TEXT, tier INTEGER, x INTEGER, y INTEGER, expires_at INTEGER)")
            await conn.commit()
        for i in range(3):
            assert await db.create_wild_estate(i, 0, "vyrubka", 1, 9999999999)
        assert await db.create_wild_estate(3, 0, "vyrubka", 1, 9999999999) is None
        # Соединения переиспользуются и лежат в пуле — на Windows папку с базой
        # нельзя удалить, пока файл держит открытым хвост.
        await db.close_sessions()
    db.DB_PATH = old
    print("estate location limit: OK")


if __name__ == "__main__":
    asyncio.run(main())
