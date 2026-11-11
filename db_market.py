# -*- coding: utf-8 -*-
"""
Рынок: заказы на продажу и покупку.

Вынесено из db_queries.py; db.py остаётся фасадом.
"""
import time
import aiosqlite


from db_core import _session  # noqa: F401 — соединения живут в ядре

from db_common import log_res


async def get_market_orders(resource: str | None = None) -> list:
    from game.market import MARKET_ORDER_TTL_SEC
    min_created = int(time.time()) - MARKET_ORDER_TTL_SEC
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        if resource:
            cur = await db.execute(
                "SELECT * FROM market_orders WHERE remaining > 0 AND resource = ? AND created_at >= ? ORDER BY id",
                (resource, min_created),
            )
        else:
            cur = await db.execute(
                "SELECT * FROM market_orders WHERE remaining > 0 AND created_at >= ? ORDER BY id",
                (min_created,),
            )
        return [dict(row) for row in await cur.fetchall()]


async def create_market_order(vk_id: int, resource: str, amount: int, price: int) -> int:
    """Выставить лот: лимит лотов и списание товара — одной заявкой.

    Под замком (`BEGIN IMMEDIATE`) сверяется число лотов: два одновременных
    выставления не перешагнут `MARKET_MAX_LOTS`, и товар спишется ровно один раз.
    """
    import config as _cfg
    async with _session(isolation_level=None) as db:
        await db.execute("BEGIN IMMEDIATE")
        try:
            cur = await db.execute("SELECT COUNT(*) FROM market_orders WHERE seller_vk_id = ? AND remaining > 0", (vk_id,))
            row = await cur.fetchone()
            if (row[0] or 0) >= _cfg.MARKET_MAX_LOTS:
                await db.execute("ROLLBACK")
                return -1
            cur = await db.execute(f"UPDATE players SET {resource} = {resource} - ? WHERE vk_id = ? AND {resource} >= ?", (amount, vk_id, amount))
            if cur.rowcount == 0:
                await db.execute("ROLLBACK")
                return 0
            cur = await db.execute("INSERT INTO market_orders (seller_vk_id, resource, amount, remaining, price, created_at) VALUES (?, ?, ?, ?, ?, ?)", (vk_id, resource, amount, amount, price, int(time.time())))
            oid = cur.lastrowid
            await db.execute("UPDATE players SET market_trades = market_trades + 1 WHERE vk_id = ?", (vk_id,))
            await db.execute("COMMIT")
        except Exception:
            await db.execute("ROLLBACK")
            raise
    await log_res(vk_id, "market", {resource: -int(amount)}, "лот выставлен")
    return oid


async def get_market_order(order_id: int):
    """Получить лот рынка по ID."""
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM market_orders WHERE id = ?", (order_id,))
        row = await cur.fetchone()
        return dict(row) if row else None


async def cancel_market_order(seller_vk_id: int, order_id: int) -> None:
    """Продавец снимает свой лот с продажи: остаток возвращается в казну.

    Лот берётся заявкой (`UPDATE … WHERE remaining = ?`): сверка идёт по тому же
    числу, что прочитано, — два нажатия «снять» вернут остаток один раз, а не
    дважды, и уже разобранный лот не вернёт чужие покупки назад.
    """
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT resource, remaining FROM market_orders WHERE id = ? AND seller_vk_id = ?",
            (order_id, seller_vk_id),
        )
        order = await cur.fetchone()
        if order is None or order["remaining"] <= 0:
            return
        claim = await db.execute(
            "UPDATE market_orders SET remaining = 0 WHERE id = ? AND remaining = ?",
            (order_id, order["remaining"]),
        )
        if claim.rowcount == 0:
            await db.rollback()      # лот уже снят или разобран
            return
        await db.execute(
            "UPDATE players SET {} = {} + ? WHERE vk_id = ?".format(order["resource"], order["resource"]),
            (order["remaining"], seller_vk_id),
        )
        await db.commit()
    await log_res(seller_vk_id, "market", {order["resource"]: int(order["remaining"])},
                  "лот снят")


async def expire_market_orders(now: int | None = None) -> int:
    """Лоты, висящие дольше MARKET_ORDER_TTL_SEC, снимаются: остаток возвращается.

    Возвращает число смещённых лотов."""
    from game.market import MARKET_ORDER_TTL_SEC
    now = now or int(time.time())
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT id, seller_vk_id, resource, remaining FROM market_orders"
            " WHERE remaining > 0 AND created_at < ?", (now - MARKET_ORDER_TTL_SEC,)
        )
        rows = [dict(r) for r in await cur.fetchall()]
        expired = 0
        returned = []
        for order in rows:
            # Лот берётся заявкой: два прохода задачника вернут остаток один раз.
            claim = await db.execute(
                "UPDATE market_orders SET remaining = 0 WHERE id = ? AND remaining = ?",
                (order["id"], order["remaining"]),
            )
            if claim.rowcount == 0:
                continue
            await db.execute(
                "UPDATE players SET {} = {} + ? WHERE vk_id = ?".format(order["resource"], order["resource"]),
                (order["remaining"], order["seller_vk_id"]),
            )
            returned.append(order)
            expired += 1
        await db.commit()
    for order in returned:
        await log_res(int(order["seller_vk_id"]), "market",
                      {order["resource"]: int(order["remaining"])},
                      "лот истёк и снят")
    return expired


async def buy_market_order(buyer_vk_id: int, order_id: int, amount: int) -> tuple[bool, int, int]:
    """Покупка лота. Возвращает (успех, сумма_золота, seller_vk_id)."""
    async with _session() as db:
        db.row_factory = aiosqlite.Row
        order = await (await db.execute("SELECT * FROM market_orders WHERE id = ? AND remaining > 0", (order_id,))).fetchone()
        if order is None or order["seller_vk_id"] == buyer_vk_id:
            return False, 0, 0
        seller_id = order["seller_vk_id"]
        amount = min(amount, order["remaining"])
        total = amount * order["price"]
        # Товар забираем заявкой ДО золота: два покупателя, нажавшие «купить»
        # разом, получат остаток лота по очереди, а не один и тот же товар дважды.
        claim = await db.execute(
            "UPDATE market_orders SET remaining = remaining - ? WHERE id = ? AND remaining >= ?",
            (amount, order_id, amount))
        if claim.rowcount == 0:
            await db.rollback()
            return False, 0, seller_id
        cur = await db.execute("UPDATE players SET gold = gold - ? WHERE vk_id = ? AND gold >= ?", (total, buyer_vk_id, total))
        if cur.rowcount == 0:
            await db.rollback()
            return False, 0, seller_id
        await db.execute("UPDATE players SET gold = gold + ? WHERE vk_id = ?", (total, seller_id))
        await db.execute(f"UPDATE players SET {order['resource']} = {order['resource']} + ? WHERE vk_id = ?", (amount, buyer_vk_id))
        await db.execute("UPDATE players SET market_trades = market_trades + 1 WHERE vk_id = ?", (buyer_vk_id,))
        await db.commit()
    await log_res(buyer_vk_id, "market",
                  {"gold": -int(total), order["resource"]: int(amount)},
                  "покупка на торгу")
    await log_res(seller_id, "market", {"gold": int(total)}, "продажа на торгу")
    return True, total, seller_id
