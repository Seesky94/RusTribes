# -*- coding: utf-8 -*-
"""Заявка на чужую строку в пути: поход или караван.

Боевые пути бьют по чужим ратям и обозам в поле, и у всех у них один порядок:

  ЗАНЯТЬ (`take`) — на строке ставится право боя (`held_until`), и её срок
  отодвигается вперёд. Задачник берёт только созревшее и незанятое, а всякий,
  кто правит чужие строки в пути (например, отмена сбора), занятую не трогает.
  Заявку получает ровно один вызов — в один UPDATE, без окна между чтением и
  записью.

  ПРОВЕРИТЬ ИСХОД (`settle`) — поход снимается или уцелевшая рать ложится в
  строку (право при этом снимается). False значит, что строка уже не наша:
  тогда ни остатков домой, ни добычи, иначе то и другое выпадет дважды.

  ОТПУСТИТЬ (`release`) — бой не состоялся (или он нам не нужен): право
  снимается, строке возвращается прежний срок, и рать идёт своим путём.
  Записанный исход отпустить уже нельзя — ``release`` вернёт False.

Всякое, что правит чужую строку в бою (встреча, перехват рати и каравана),
живёт одним этим порядком.
"""
import time
from contextlib import asynccontextmanager
from dataclasses import dataclass

import config
import db


@dataclass(frozen=True)
class Claim:
    """Право на чужую строку в пути, взятое на время боя."""
    kind: str          # "march" — поход, "transfer" — караван
    row_id: int
    ready_at: int      # срок строки до заявки
    until: int         # срок, на который заявка её отложила
    vk_id: int         # чей это поход или обоз


async def take(kind: str, row_id: int, ready_at: int, vk_id: int = 0,
               hold_sec: int | None = None, now: int | None = None) -> Claim | None:
    """Занять чужую строку на время боя. None — она уже ушла своим ходом."""
    now = int(now or time.time())
    until = now + int(hold_sec or config.CLAIM_HOLD_SEC)
    if not await db.hold_row(kind, int(row_id), until, now=now):
        return None
    return Claim(kind=str(kind), row_id=int(row_id), ready_at=int(ready_at),
                 until=until, vk_id=int(vk_id))


async def settle(claim: Claim, army: dict | None = None, delay_sec: int = 0) -> bool:
    """Записать исход боя в занятую строку.

    ``army=None`` — строка снимается (вражеская рать разбита, обоз разграблен);
    иначе уцелевшие ложатся в поход и он идёт дальше, а срок сдвигается на
    ``delay_sec`` — поле боя отняло время. False — строка уже не наша.
    """
    if claim.kind == "transfer":
        # У обоза исхода на будущее нет: он либо наш, либо уехал.
        return await db.remove_transfer(claim.row_id)
    if army is None:
        return await db.delete_march_by_id(claim.row_id)
    ready_at = max(claim.ready_at + int(delay_sec), int(time.time()) + 1)
    return await db.update_march_army(claim.row_id, army, ready_at)


async def release(claim: Claim) -> bool:
    """Отпустить заявку: строке возвращается прежний срок. False — исход записан."""
    return await db.release_row(claim.kind, claim.row_id, claim.until, claim.ready_at)


@asynccontextmanager
async def guard(claim: Claim):
    """Бой под заявкой: сбой отпускает строку, исход записывает `settle`.

    Без этого брошенная посреди боя рать или обоз ждали бы своего срока
    впустую — чужой поход стоял бы на месте весь `CLAIM_HOLD_SEC`.
    """
    try:
        yield claim
    except Exception:
        await release(claim)
        raise
