# -*- coding: utf-8 -*-
"""Уборка мусора в папке проекта: план по умолчанию, удаление — по --apply.

Правила живут в ``game/janitor.py``, потому что тем же правилам следует
ежедневный свипер бота: он убирает старые копии базы сам, без человека. Этот
скрипт — ручной вход в ту же уборку, чтобы посмотреть, что уйдёт, и убрать
разом. Тем же сроком чистится старая десятина в журналах казны братчин: она
пишется десятками в час, а нужна только семидневной сводке.

Запуск (из корня проекта):
    python scripts/cleanup_junk.py            # показать план уборки
    python scripts/cleanup_junk.py --apply    # убрать и сказать, сколько освободилось
"""
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import db  # noqa: E402
from game.janitor import KEEP_TITHE_DAYS, ROOT, cleanup, format_report, tithe_cutoff  # noqa: E402


def main() -> int:
    apply = "--apply" in sys.argv[1:]
    doomed, freed = cleanup(apply=apply)
    print(format_report(doomed, freed, apply))
    removed = asyncio.run(db.prune_treasury_tithe(tithe_cutoff(), apply=apply))
    if removed:
        print("Журналы казны братчин: {} записей десятины старше {} суток — {}".format(
            removed, KEEP_TITHE_DAYS, "убрано" if apply else "можно убрать"))
    if not apply and (doomed or removed):
        print("\nУбрать: python scripts/cleanup_junk.py --apply")
    return 0


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass
    sys.exit(main())
