# -*- coding: utf-8 -*-
"""Запросы к БД собраны из доменных модулей (db_common, db_army, ...).

Раньше всё жило в одном файле на 5 200+ строк; теперь каждый домен —
свой файл, а этот модуль только реэкспортирует имена, чтобы весь код
продолжал ходить через db.<функция>. db.py остаётся фасадом.
"""
import logging

log = logging.getLogger("game")

import db_core


async def close_sessions() -> None:
    """Закрыть пул соединений (реэкспорт для db-фасада и тестов)."""
    await db_core.close_sessions()


from db_common import *  # noqa: F401,F403

from db_notifications import *  # noqa: F401,F403

from db_army import *  # noqa: F401,F403

from db_sciences import *  # noqa: F401,F403

from db_expeditions import *  # noqa: F401,F403

from db_market import *  # noqa: F401,F403

from db_estates import *  # noqa: F401,F403

from db_world import *  # noqa: F401,F403

from db_marches import *  # noqa: F401,F403

from db_clans import *  # noqa: F401,F403

from db_keep import *  # noqa: F401,F403

from db_meta import *  # noqa: F401,F403

from db_garrisons import *  # noqa: F401,F403

from db_rallies import *  # noqa: F401,F403

from db_patrol import *  # noqa: F401,F403

