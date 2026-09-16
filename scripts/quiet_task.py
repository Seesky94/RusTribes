#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Безоконный пуск заданий: ни одного мигающего окна.

Зачем. Задание планировщика в сессии пользователя запускалось через ASCII-обёртку
`.bat`, то есть через `cmd.exe`. Консольное окно `cmd.exe` живёт доли секунды, но
мигает — и раз в пять минут это видно на экране. Запустить игру без окна было
можно только потому, что её поднимает `pythonw.exe` (GUI-подсистема, консоли не
создаёт), а вот обёртка перед ним — обычный `cmd.exe`, и окно давала именно она.

Как теперь. Задание запускает **сразу `pythonw.exe`** с этим файлом: консоли нет
ни на мгновение и ни в какой сессии. Всё, что раньше делала обёртка, делает код:

  * `cd` в корень проекта — здесь, по `Path(__file__)`;
  * библиотеки проекта в `sys.path` — обычным случаем хватает пользовательской
    площадки (задание идёт тем же пользователем), а для чужой учётной записи есть
    `--libs`/`--userbase`: без них задание от SYSTEM падало на первом же импорте
    (`import dotenv` в `runtime.py`), и причина никуда не попадала — у `pythonw` нет
    консоли, а значит и вывода;
  * вывод — в `logs/ops/task_out.log`: и обычный, и аварийный. Молчание сторожа
    («чинить было нечего») и неслучившееся задание выглядят одинаково, и без
    записанной причины разбирать это нечем.

Работы (`JOBS`) — тот же список, что описывает `install_tasks.py`: там из имени
задания берётся ярлык, здесь из ярлыка — доводы для `watchdog.py`. Совпадение
проверяет тест, чтобы список не разошёлся с тем, что реально стоит в планировщике.
"""
import argparse
import os
import runpy
import sys
import time
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WATCHDOG = ROOT / "scripts" / "watchdog.py"
LOG_PATH = ROOT / "logs" / "ops" / "task_out.log"

# Окно владельца: рабочая страховка работает с 8:00 до 17:00 МСК. Здесь — своя
# копия, потому что `watchdog.py` тянет библиотеки проекта (`runtime.py` →
# `dotenv`), а этот файл обязан подниматься даже там, где их не видно: он и нужен
# ровно затем, чтобы сказать, что не так. Совпадение с `watchdog.DEFAULT_WINDOW`
# проверяет `test_watchdog`.
WINDOW = "08:00-17:00"

# Ярлык задания → доводы для сторожа. Ярлык уезжает и в `--trace-tag`: по нему в
# `logs/ops/task_runs.log` видно, кто именно пускал — задание без входа, что встаёт
# при запуске системы, или запасное, что работает, пока пользователь вошёл.
JOBS = {
    "boot": ("--ensure", "--window", WINDOW, "--trace", "--trace-tag", "boot"),
    "logon": ("--ensure", "--window", WINDOW, "--trace", "--trace-tag", "logon"),
    "tick": ("--ensure", "--window", WINDOW, "--trace", "--trace-tag", "tick"),
    "tick-login": ("--ensure", "--window", WINDOW, "--trace", "--trace-tag", "tick-login"),
}


def job_args(job) -> list:
    """Доводы сторожа для работы. Неизвестная работа — пустая строка в отчёте, а не
    падение задания: лучше промолчать, чем оставить след из трейсбека."""
    return list(JOBS.get(job, ()))


def project_libs(userbase=None) -> list:
    """Где лежат библиотеки проекта: (площадка пользователя, site-packages).

    Задание тем же пользователем видит их и так; чужой учётной записи (SYSTEM)
    нужен явный путь — тогда `install_tasks.py` передаёт его доводами.
    """
    if userbase:
        base = Path(userbase)
        return [base, base / "Python{}{}".format(*sys.version_info[:2]) / "site-packages"]
    import site
    paths = []
    try:
        paths.append(Path(site.getuserbase()))
        paths.append(Path(site.getusersitepackages()))
    except Exception:
        pass
    return [p for p in paths if p and p.is_dir()]


def use_libs(userbase=None, libs=None) -> list:
    """Добавить библиотеки проекта в `sys.path` и вернуть пути — их надо унаследовать.

    В переменные окружения кладём тоже: `pythonw` запускает игру **своим** потомком,
    и без этого дочерний процесс искал бы библиотеки там же, где не нашёл сам.

    `libs` — точный каталог `site-packages` проекта (так задание от чужой учётной
    записи обходится без гаданья о её `%APPDATA%`): он короток и потому всегда
    влезает в командную строку задания, где `--userbase` уже на границе лимита
    `schtasks`.
    """
    paths = []
    for path in project_libs(userbase):
        text = str(path)
        if text not in sys.path:
            sys.path.insert(0, text)
        paths.append(text)
    if userbase and paths:
        os.environ["PYTHONUSERBASE"] = paths[0]
    extra = [p for p in (libs or "").split(os.pathsep) if p]
    for path in extra:
        if path not in sys.path:
            sys.path.insert(0, path)
    for_env = extra or ([paths[1]] if userbase and len(paths) > 1 else [])
    if for_env:
        os.environ["PYTHONPATH"] = os.pathsep.join(for_env)
    return paths + extra


def open_log():
    """Журнал пуска задания: дописываем, не перезаписываем — прошлые пуски нужны.

    Кодировка явная и с заменой нечитаемого: иначе `pythonw` роняет журнал на
    первой же непечатной букве (так уже терялся вывод `powercfg` и `schtasks`).
    """
    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    return open(LOG_PATH, "a", encoding="utf-8", errors="replace")


def stamp() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S")


def run(job, argv) -> int:
    """Отработать работу: всё в журнал, включая аварийное.

    `SystemExit` от сторожа — не ошибка, а его ответ: `watchdog.py` так сообщает,
    чем кончилась проверка. Записываем номер, чтобы по журналу было видно итог.
    """
    with open_log() as log:
        log.write("{} задание «{}»: старт (pythonw, без окна)\n".format(stamp(), job))
        log.flush()
        stdout, stderr = sys.stdout, sys.stderr
        sys.stdout = sys.stderr = log
        code = 0
        try:
            # Сторож ждёт своё имя первым доводом — как если бы его позвали прямо.
            sys.argv = [str(WATCHDOG)] + list(argv)
            runpy.run_path(str(WATCHDOG), run_name="__main__")
        except SystemExit as exit_:
            code = exit_.code if isinstance(exit_.code, int) else 0
        except BaseException:
            code = 1
            traceback.print_exc(file=log)
        finally:
            sys.stdout, sys.stderr = stdout, stderr
            log.write("{} задание «{}»: итог {}\n".format(stamp(), job, code))
        return code


def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        description="Безоконный пуск задания бота (вызывается планировщиком)")
    parser.add_argument("job", help="работа: {}".format(", ".join(sorted(JOBS))))
    parser.add_argument("--userbase", default=None,
                        help="площадка пользователя, чьи библиотеки видит проект "
                             "(нужно заданию от чужой учётной записи)")
    parser.add_argument("--libs", default=None,
                        help="каталог site-packages проекта — то же самое точным путём")
    parser.add_argument("--print-action", action="store_true",
                        help="показать, что делает работа, и выйти (проверка)")
    return parser.parse_args(argv)


def main(argv=None) -> int:
    args = parse_args(argv)
    if args.print_action:
        # Что именно задание просит у сторожа: видно в `--status`, не заглядывая в код.
        print("{}: {}".format(args.job, " ".join(job_args(args.job))))
        return 0
    os.chdir(ROOT)
    use_libs(args.userbase, args.libs)
    return run(args.job, job_args(args.job))


if __name__ == "__main__":
    sys.exit(main())
