# -*- coding: utf-8 -*-
"""Уборка мусора: копии и выгрузки не должны решать, сколько весит проект.

Зачем отдельный модуль. За считанные дни в папке накопилось то, что копится
само: ежедневные копии базы (тридцать — так и задумано), снимки кода в
backups/snapshots (их делает scripts/backup_project.py), разовые выгрузки
прогонов и проб в logs/. По отдельности ничего страшного, вместе — десятки
мегабайт, среди которых половина не нужна никому: снимки кода недельной
давности, старые копии базы, отчёты проб, которых уже нет.

Правила — по сроку и по числу, а не по памяти о том, что когда писалось:

* ``data/backups`` — ежедневные копии базы (месяц хранит свипер бота); здесь
  подчищаются те, которых свипер не видит: ручные ``game.db.bak_*``;
* ``backups/snapshots`` — снимки кода: держим последние несколько;
* ``logs`` — рабочие файлы бота (bot.log и его ротации, пульс, pid, лок) не
  трогаем никогда, а разовые выгрузки старше суток убираем;
* ``logs/ops`` — то же про сторожа и расписание: его лог, пульс, PID, следы
  пусков и флаги (``bot.stop``, ``bot.hold``, ``bot.home``) остаются при любом
  возрасте,
  а разовые выгрузки проб уходят по тому же сроку — вместе с логом прогонов
  ``tests.log`` (туда пишут тесты, чтобы не сыпаться в боевой лог игры);
* журнал движений ресурсов игрока (``KEEP_RES_LOG_DAYS``): одна строка на
  каждое движение добра, нужна для разбора и возврата — месяц;
* уведомления и вести битв (``KEEP_NOTIFICATIONS_DAYS``,
  ``KEEP_BATTLE_HISTORY_DAYS``): квартал памяти, дальше только вес;
* журнал казны братчины — десятина (``KEEP_TITHE_DAYS``): это единственная
  запись журнала, которая пишется десятками в час (каждый род каждого
  грабежа — своя строка), а нужна лишь для суточной сводки, поэтому старое
  уходит. Вклады, выдачи и свитки не трогаются никогда.

Ничего не удаляется молча: сначала план — «что уйдёт и сколько это весит».
Сроки для записей в базе — здесь, а само удаление — в ``db_queries`` (одним
``DELETE``): правила должны быть в одном месте, а доступ к базе — в одном.
"""
import shutil
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

KEEP_DAILY_DB = 30      # столько же, сколько хранит свипер бота
KEEP_MANUAL_DB = 3      # ручные копии базы в data/
KEEP_SNAPSHOTS = 8      # снимки кода в backups/snapshots
LOGS_SCRATCH_AGE = 24 * 3600
KEEP_TITHE_DAYS = 30    # десятина в журнале казны братчины; сводка — 7 суток
KEEP_RES_LOG_DAYS = 30  # журнал движений ресурсов: месяц разбора и хватит
KEEP_NOTIFICATIONS_DAYS = 90  # уведомления: дольше квартала игрокам не нужны
KEEP_BATTLE_HISTORY_DAYS = 90  # вести битв: дольше квартала не нужны

# Что в logs/ трогать нельзя: без этих файлов бот не поднимется или потеряет
# связь с тем, кто за ним следит.
LOG_KEEP_NAMES = {
    "bot.pid", "bot.heartbeat", "bot.vk", "bot.code",
    "bot_stderr.log", "bot_stdout.log",
    "console.log", "my_rpg.lock", "full_test.log", "full_test.err",
}
LOG_KEEP_PREFIXES = ("bot.log",)

# То же для logs/ops: сторож и расписание. Лог сторожа ведётся постоянно,
# следы пусков и журнал заданий — рабочая память расписания, а флаги
# (bot.stop, bot.hold, bot.home) держат остановку, придержку и «хозяин дома»
# живыми. Флаг «хозяин дома» тут особенно нельзя убирать: он лежит столько,
# сколько хозяин дома, а снесённый уборкой он вернул бы сторожа в окно
# часов — тихо, среди ночного плана уборки.
OPS_KEEP_NAMES = {
    "watchdog.log", "watchdog.pid", "watchdog.heartbeat",
    "task_runs.log", "task_out.log", "bot.stop", "bot.hold", "bot.home",
}
OPS_KEEP_PREFIXES = ("task_runs.",)


def _size(path: Path) -> int:
    """Сколько занимает файл или папка (без падения на битых путях)."""
    try:
        if path.is_dir():
            return sum(f.stat().st_size for f in path.rglob("*") if f.is_file())
        return path.stat().st_size
    except OSError:
        return 0


def _remove(path: Path) -> None:
    if path.is_dir():
        shutil.rmtree(path, ignore_errors=True)
    else:
        path.unlink(missing_ok=True)


def _newest_first(paths: list) -> list:
    return sorted(paths, key=lambda p: p.stat().st_mtime, reverse=True)


def tithe_cutoff(now=None) -> int:
    """Граница десятины в журнале казны: всё, что раньше — ей уже никто не читает.

    Сводка в экране показывает семь суток (`screens.clan.TITHE_DAYS`), так что
    месячный запас сырых записей с избытком закрывает и разбор, и проверки.
    """
    moment = time.time() if now is None else now
    return int(moment) - KEEP_TITHE_DAYS * 86400


def res_log_cutoff(now=None) -> int:
    """Граница журнала движений ресурсов: старше — разбору уже не нужны.

    Месяц — это про разбор жалобы, которая пришла через неделю, а не про игру
    сегодня. Записи пишутся на каждое движение, так что срок здесь решает
    вес базы, а не память о прошлом.
    """
    moment = time.time() if now is None else now
    return int(moment) - KEEP_RES_LOG_DAYS * 86400


def notifications_cutoff(now=None) -> int:
    """Граница уведомлений: старше — уже не нужны."""
    moment = time.time() if now is None else now
    return int(moment) - KEEP_NOTIFICATIONS_DAYS * 86400


def battle_history_cutoff(now=None) -> int:
    """Граница вести битв: старше — уже не нужны."""
    moment = time.time() if now is None else now
    return int(moment) - KEEP_BATTLE_HISTORY_DAYS * 86400


def plan(root=ROOT, now=None) -> list:
    """Что уйдёт при уборке: [(путь, байт, почему)] — без единого удаления."""
    root = Path(root)
    now = time.time() if now is None else now
    doomed = []

    daily = _newest_first([p for p in (root / "data" / "backups").glob("game_*.db")])
    for path in daily[KEEP_DAILY_DB:]:
        doomed.append((path, _size(path), "копей базы больше, чем хранит свипер"))

    manual = _newest_first(list((root / "data").glob("game.db.bak_*")))
    for path in manual[KEEP_MANUAL_DB:]:
        doomed.append((path, _size(path), "старая ручная копия базы"))

    snaps = _newest_first([p for p in (root / "backups" / "snapshots").glob("*")])
    for path in snaps[KEEP_SNAPSHOTS:]:
        doomed.append((path, _size(path), "снимок кода постарше"))

    doomed += _scratch(root / "logs", LOG_KEEP_NAMES, LOG_KEEP_PREFIXES, now)
    doomed += _scratch(root / "logs" / "ops", OPS_KEEP_NAMES, OPS_KEEP_PREFIXES,
                       now)
    return doomed


def _scratch(directory: Path, keep_names, keep_prefixes, now: float) -> list:
    """Разовые выгрузки в папке журналов: всё старое, кроме рабочих файлов.

    В подпапки не заходим: в logs/ops живут журналы и флаги, и завести там
    своё гнездо выгрузок — это уже не «мусор накопился», а чья-то работа.
    """
    doomed = []
    if not directory.is_dir():
        return doomed
    for path in sorted(directory.iterdir()):
        if path.is_dir():
            continue
        if path.name in keep_names:
            continue
        if any(path.name.startswith(pref) for pref in keep_prefixes):
            continue
        try:
            age = now - path.stat().st_mtime
        except OSError:
            continue
        if age > LOGS_SCRATCH_AGE:
            doomed.append((path, _size(path), "разовая выгрузка прогона"))
    return doomed


def cleanup(root=ROOT, apply=False, now=None) -> tuple:
    """(план, освобождено байт). Удаляет только при apply=True."""
    root = Path(root)
    doomed = plan(root, now)
    freed = 0
    if apply:
        for path, size, _why in doomed:
            _remove(path)
            freed += size
    else:
        freed = sum(size for _p, size, _why in doomed)
    return doomed, freed


def format_report(doomed: list, freed: int, applied: bool) -> str:
    """Отчёт уборки: строки «что и почему» и общий итог."""
    head = "Уборка: {} объектов, {} — {}".format(
        len(doomed), _mb(freed), "удалено" if applied else "можно убрать")
    lines = [head]
    for path, size, why in doomed[:20]:
        lines.append("   {} ({}) — {}".format(_short(path), _mb(size), why))
    if len(doomed) > 20:
        lines.append("   … и ещё {}".format(len(doomed) - 20))
    return "\n".join(lines)


def _short(path: Path) -> str:
    try:
        return str(path.relative_to(ROOT)).replace("\\", "/")
    except ValueError:
        return str(path)


def _mb(size: int) -> str:
    if size >= 1024 * 1024:
        return "{:.1f} МБ".format(size / 1024 / 1024)
    return "{:.0f} КБ".format(size / 1024)
