# -*- coding: utf-8 -*-
"""Уборка мусора в папке проекта: план по умолчанию, удаление — по --apply.

Правила живут в ``game/janitor.py``, потому что тем же правилам следует
ежедневный свипер бота: он убирает старые копии базы сам, без человека. Этот
скрипт — ручной вход в ту же уборку, чтобы посмотреть, что уйдёт, и убрать
разом. Теми же сроками чистятся записи в базе: старая десятина в журналах
казны братчин (пишется десятками в час, а нужна только семидневной сводке)
и старые движения из журнала ресурсов игроков (по ним разбирают пропажи,
но месячной глубины для этого довольно).

Запуск (из корня проекта):
    python scripts/cleanup_junk.py            # показать план уборки
    python scripts/cleanup_junk.py --apply    # убрать и сказать, сколько освободилось
"""
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import db  # noqa: E402
from game.janitor import (  # noqa: E402
    KEEP_RES_LOG_DAYS, KEEP_TITHE_DAYS, ROOT, cleanup, format_report,
    res_log_cutoff, tithe_cutoff,
)


def main() -> int:
    apply = "--apply" in sys.argv[1:]
    doomed, freed = cleanup(apply=apply)
    print(format_report(doomed, freed, apply))
    removed = asyncio.run(db.prune_treasury_tithe(tithe_cutoff(), apply=apply))
    if removed:
        print("Журналы казны братчин: {} записей десятины старше {} суток — {}".format(
            removed, KEEP_TITHE_DAYS, "убрано" if apply else "можно убрать"))
    log_gone = asyncio.run(db.prune_res_log(res_log_cutoff())) if apply else 0
    old_log = asyncio.run(db.count_res_log_older(res_log_cutoff())) if not apply else 0
    if apply and log_gone:
        print("Журналы ресурсов: {} записей старше {} суток — убрано".format(
            log_gone, KEEP_RES_LOG_DAYS))
    if not apply and old_log:
        print("Журналы ресурсов: {} записей старше {} суток — можно убрать".format(
            old_log, KEEP_RES_LOG_DAYS))
    if not apply and (doomed or removed or old_log):
        print("\nУбрать: python scripts/cleanup_junk.py --apply")
    return 0


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass
    sys.exit(main())
