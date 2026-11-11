# -*- coding: utf-8 -*-
"""Уборка мусора: копии держатся по числу, рабочие файлы бота — неприкосновенны.

Смысл правил в том, что они не «удаляют лишнее», а знают, что лишнее, а что
нет. Поэтому проверка смотрит на границу: тридцать первая копия базы уходит,
тридцатая остаётся; девятый снимок кода уходит, восьмой остаётся; разовая
выгрузка недельной давности уходит, а bot.log, bot.pid и пульс не трогаются
никогда — без них сторож не поймёт, что бот жив.

Проверки, по шагам:

1. план ничего не удаляет: файлы на месте после просмотра;
2. копий базы держится ровно тридцать, лишние — в плане;
3. ручных копий базы держится три;
4. снимков кода держится восемь;
5. рабочие файлы бота не трогаются, а старые выгрузки уходят;
6. свежая выгрузка (моложе суток) остаётся — по ней ещё читают прогон;
7. в logs/ops журналы сторожа и расписания целы при любом возрасте, а разовые
   выгрузки проб уходят;
8. apply убирает ровно то, что обещал план, и сообщает освобождённое;
9. срок для десятины в журнале казны считается ровно на месяц назад (само
   удаление живёт в db_queries и стережётся проверкой казны).
"""
import os
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from game import janitor  # noqa: E402

DAY = 24 * 3600


def _make(path: Path, size: int = 10, age: float = 0.0) -> Path:
    """Файл нужного веса и возраста: возраст считается от mtime."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x" * size)
    if age:
        when = time.time() - age
        os.utime(path, (when, when))
    return path


def main() -> int:
    root = Path(tempfile.mkdtemp())
    now = time.time()

    # 33 ежедневные копии базы: тридцать должен сберечь.
    daily = [_make(root / "data" / "backups" / "game_2026{:02d}.db".format(i),
                   size=100, age=(33 - i) * DAY)
             for i in range(33)]

    # Пять ручных копий базы: три останутся.
    manual = [_make(root / "data" / "game.db.bak_{}".format(i), size=50,
                    age=(5 - i) * DAY) for i in range(5)]

    # Десять снимков кода: восемь останутся.
    snaps = [_make(root / "backups" / "snapshots" / "snap_{:02d}".format(i),
                   size=200, age=(10 - i) * DAY) for i in range(10)]

    # Рабочие файлы бота — любые по возрасту, они неприкосновенны.
    keepers = [
        _make(root / "logs" / "bot.pid", age=90 * DAY),
        _make(root / "logs" / "bot.heartbeat", age=90 * DAY),
        _make(root / "logs" / "bot.log", age=90 * DAY),
        _make(root / "logs" / "bot.log.3", age=90 * DAY),
        _make(root / "logs" / "full_test.log", age=90 * DAY),
        _make(root / "logs" / "console.log", age=90 * DAY),
    ]

    # Разовая выгрузка недельной давности уходит, свежая — остаётся.
    scratch_old = _make(root / "logs" / "audit_final.txt", size=300, age=7 * DAY)
    scratch_new = _make(root / "logs" / "probe_out.txt", size=300, age=3600)

    # logs/ops: журналы и флаги сторожа неприкосновенны, выгрузки проб — нет.
    ops = root / "logs" / "ops"
    ops_keepers = [
        _make(ops / "watchdog.log", age=90 * DAY),
        _make(ops / "watchdog.pid", age=90 * DAY),
        _make(ops / "watchdog.heartbeat", age=90 * DAY),
        _make(ops / "task_runs.log", age=90 * DAY),
        _make(ops / "task_runs.1.log", age=90 * DAY),
        _make(ops / "task_out.log", age=90 * DAY),
        _make(ops / "bot.stop", age=90 * DAY),
        _make(ops / "bot.hold", age=90 * DAY),
        # «Хозяин дома» лежит ровно столько, сколько хозяин дома: уборщику он
        # не «выгрузка прогона», иначе флаг исчез бы тихо и сторож вернулся бы
        # в окно часов, когда хозяин как раз под рукой.
        _make(ops / "bot.home", age=90 * DAY),
    ]
    ops_old = _make(ops / "full_run_silver3.log", size=200, age=3 * DAY)
    ops_new = _make(ops / "race_verify.log", size=200, age=1800)

    doomed, freed = janitor.cleanup(root=root, now=now)
    names = {p.name for p, _s, _w in doomed}

    # 1. План — это только план.
    assert daily[0].exists() and snaps[0].exists(), "план удалил файлы до уборки"
    print("1. план ничего не удаляет: OK")

    # 2. Копии базы: уходят три самые старые, тридцать новых на месте.
    assert daily[0].name in names and daily[1].name in names \
        and daily[2].name in names, "старые копии базы не попали в план"
    assert daily[3].name not in names, "план трогает копию из тех тридцати"
    assert sum(1 for d in daily if d.name in names) == 3, "план взял не три копии"
    print("2. копий базы держится тридцать: OK")

    # 3. Ручные копии: уходят две самые старые.
    assert sum(1 for m in manual if m.name in names) == 2, "ручные копии считаются неверно"
    print("3. ручных копий держится три: OK")

    # 4. Снимки кода: уходят два самых старых.
    assert sum(1 for s in snaps if s.name in names) == 2, "снимки считаются неверно"
    assert snaps[-1].name not in names, "план трогает свежий снимок кода"
    print("4. снимков кода держится восемь: OK")

    # 5. Рабочие файлы целы, старая выгрузка — в плане.
    for keeper in keepers:
        assert keeper.name not in names, "план трогает рабочий файл {}".format(keeper.name)
    assert scratch_old.name in names, "старая выгрузка не попала в план"
    print("5. рабочие файлы бота не трогаются, старые выгрузки уходят: OK")

    # 6. Свежая выгрузка нужна: по ней читают недавний прогон.
    assert scratch_new.name not in names, "план убирает свежую выгрузку"
    print("6. свежая выгрузка остаётся: OK")

    # 7. logs/ops: журналы и флаги целы, старая выгрузка пробы — в плане.
    for keeper in ops_keepers:
        assert keeper.name not in names, \
            "план трогает рабочий файл сторожа {}".format(keeper.name)
    assert ops_old.name in names, "старая выгрузка в logs/ops не попала в план"
    assert ops_new.name not in names, "план убирает свежую выгрузку из logs/ops"
    print("7. рабочие файлы сторожа целы, выгрузки проб в logs/ops уходят: OK")

    # 8. Уборка делает ровно то, что обещала.
    plan_names = set(names)
    doomed2, freed2 = janitor.cleanup(root=root, apply=True, now=now)
    assert {p.name for p, _s, _w in doomed2} == plan_names, "уборка разошлась с планом"
    assert freed2 == freed > 0, "освобождённое не сходится: {} / {}".format(freed2, freed)
    for path, _size, _why in doomed2:
        assert not path.exists(), "уборка не убрала {}".format(path)
    assert daily[3].exists() and snaps[-1].exists() and keepers[0].exists(), \
        "уборка снесла то, что должно было остаться"
    assert scratch_new.exists(), "уборка снесла свежую выгрузку"
    assert ops_keepers[0].exists() and ops_new.exists(), \
        "уборка снесла рабочее в logs/ops"
    assert janitor.cleanup(root=root, apply=True, now=now)[0] == [], \
        "после уборки остался мусор"
    print("8. уборка делает ровно обещанное: OK ({} освобождено)".format(freed2))

    # 9. Срок десятины: граница ровно на месяц назад от переданного момента.
    assert janitor.KEEP_TITHE_DAYS == 30, janitor.KEEP_TITHE_DAYS
    stamp = 1_800_000_000
    assert janitor.tithe_cutoff(stamp) == stamp - 30 * DAY, janitor.tithe_cutoff(stamp)
    assert janitor.tithe_cutoff(stamp + DAY) - janitor.tithe_cutoff(stamp) == DAY
    print("9. граница десятины — месяц назад: OK")

    # 10. Тот же месяц держится и у журнала движений ресурсов: он пишется на
    # каждое действие игрока, и срок здесь решает вес базы.
    assert janitor.KEEP_RES_LOG_DAYS == 30, janitor.KEEP_RES_LOG_DAYS
    assert janitor.res_log_cutoff(stamp) == stamp - 30 * DAY, \
        janitor.res_log_cutoff(stamp)
    assert janitor.res_log_cutoff(stamp + DAY) - janitor.res_log_cutoff(stamp) == DAY
    print("10. граница журнала ресурсов — месяц назад: OK")

    # 11. Уведомления и вести битв держат квартал: дольше — только вес базы.
    assert janitor.KEEP_NOTIFICATIONS_DAYS == 90, janitor.KEEP_NOTIFICATIONS_DAYS
    assert janitor.notifications_cutoff(stamp) == stamp - 90 * DAY, \
        janitor.notifications_cutoff(stamp)
    print("11. граница уведомлений — квартал назад: OK")

    assert janitor.KEEP_BATTLE_HISTORY_DAYS == 90, janitor.KEEP_BATTLE_HISTORY_DAYS
    assert janitor.battle_history_cutoff(stamp) == stamp - 90 * DAY, \
        janitor.battle_history_cutoff(stamp)
    print("12. граница вести битв — квартал назад: OK")

    print("Уборка мусора: проверки пройдены.")
    return 0


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass
    sys.exit(main())
