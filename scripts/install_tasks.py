# -*- coding: utf-8 -*-
"""Задания Windows: бот и сторож живут без входа в систему.

Зачем это. Автозагрузка из папки «Автозагрузка» срабатывает только **после входа**
в систему: после перезагрузки Windows стоит на экране входа, и пока никто не вошёл,
бот лежит — а владелец в это время на работе. Задание планировщика с «выполнять вне
зависимости от входа» закрывает эту дыру: система сама будит присмотр, без экрана
входа и без автовхода с паролем в реестре.

Что ставится — четыре задания, и все делают одно и то же дело (`watchdog.py
--ensure --window 08:00-17:00`), но в разное время:

  * `my_rpg_bot_boot` — при запуске системы: поднять игру, а если сейчас рабочее
    окно владельца (8:00–17:00 МСК) — то и сторожа;
  * `my_rpg_bot_logon` — при входе пользователя: то же самое, но через секунды после
    загрузки. С автовходом (см. `install_autologon.py`) это и есть «после перезагрузки
    бот встал сам»; учётных данных не требует вовсе;
  * `my_rpg_bot_tick` — раз в пять минут: то же самое, то есть страховка от падений
    и зависаний. Круглосуточно, но вне окна игру только поднимает (см. `watchdog.py`);
  * `my_rpg_tick_login` — то же, что `tick`, но без учётных данных: ставится обычной
    консолью и работает, пока пользователь вошёл в систему.

Все действия запускают `pythonw.exe` **напрямую** — с `scripts/quiet_task.py` и
ярлыком работы («boot», «logon», «tick», «tick-login»). Обёртки `.bat` были здесь раньше, но
каждая шла через `cmd.exe`, а консольное окно `cmd.exe` живёт доли секунды и мигает:
задание в сессии пользователя показывало окно раз в пять минут. `pythonw.exe` —
GUI-подсистема, консоли не создаёт вовсе, поэтому окна больше нет ни в одной сессии
(и игру он всё равно поднимал именно так). То, что делала обёртка — переход в корень
проекта, библиотеки проекта, вывод в `logs/ops/task_out.log`, — теперь делает код:
см. `quiet_task.py`.

У каждой работы своё имя в следе: каждый пуск оставляет строку в
`logs/ops/task_runs.log` вида «tick: вне окна · игра не трогана». По этому имени
видно, кто именно пускал — задание без входа или запасное, что работает, пока
пользователь вошёл. Без имени неслучившееся задание не отличить от тихого, когда
чинить было нечего, а два задания выглядели бы одним.

Третий путь, `--logged-on`, — без учётных данных и без прав: задание работает,
пока пользователь вошёл в систему. Простой после перезагрузки до входа оно не
закрывает, зато ставится всегда и сразу; если задания выше работают, оно снимается,
чтобы не делать ту же работу дважды.

Под кем работают. Игра и сторож — один хозяин, поэтому есть два пути:

  * `--system` — от имени SYSTEM: пароля не нужно никогда, но нужны права
    администратора (одна команда из консоли администратора);
  * без флага — от имени текущего пользователя с сохранённым паролем: прав
    администратора не нужно, но пароль спрашивается один раз, здесь и сейчас.

Почему нельзя без пароля и без прав: задание, которое работает без входа в систему,
обязано кем-то быть — либо SYSTEM (это админ), либо пользователем с сохранёнными
учётными данными. Третьего пути у Windows нет.

Смена хозяина. Windows отдаёт задание только тому, кто его поставил: задание от SYSTEM
обычной консолью не переписать (`schtasks /create /f` ответит «Отказано в доступе»), и
на машине остался бы чужой хозяин — он поднимает свою копию игры, а наша её не
открывает и потому считает живой (`pid_alive`). Двух хозяев у одной игры быть не должно,
поэтому `--install` сперва смотрит, чьё задание стоит, и чужое снимает сам; не вышло —
останавливается и просит один запуск с правами: `--drop-alien`. Он же гасит игру,
поднятую чужим хозяином: иначе своя копия не появилась бы никогда — старая считается
живой по «не проверить».

Что видно без прав. Задание от SYSTEM Windows прячет от обычного пользователя:
на запрос отвечает «Отказано в доступе». Поэтому `--status` честно говорит «есть, но
не видно без прав», а одна команда `--open-access` (нужен админ) раздаёт на задания
чтение и запуск: после неё и состояние, и ручной пуск видны из обычной консоли,
а менять задания по-прежнему может только администратор.

Запуск:
    python scripts/install_tasks.py --status                 # что стоит и когда работало
    python scripts/install_tasks.py --install                # от имени себя (спросит пароль)
    python scripts/install_tasks.py --install --system       # от имени SYSTEM (нужен админ)
    python scripts/install_tasks.py --install --logged-on    # без прав и пароля: пока пользователь вошёл
    python scripts/install_tasks.py --drop-alien             # снять чужие задания (нужен админ)
    python scripts/install_tasks.py --open-access            # сделать задания видными (нужен админ)
    python scripts/install_tasks.py --diagnose               # триггеры, условия, итог последнего запуска
    python scripts/install_tasks.py --run tick               # выполнить задание сейчас (проверка)
    python scripts/install_tasks.py --remove                 # снять оба задания
"""
import argparse
import getpass
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

import quiet_task  # noqa: E402  (путь добавляется выше)
from install_autostart import run_tool  # noqa: E402  (путь добавляется выше)
from runtime import BOT_PID_PATH  # noqa: E402
from watchdog import (  # noqa: E402
    DEFAULT_WINDOW, pid_alive, process_owner, pythonw, read_pid, window_state)

TASK_BOOT = "my_rpg_bot_boot"
TASK_TICK = "my_rpg_bot_tick"
# Третье задание — на случай, когда прав на первые два нет: оно ставится обычной
# консолью (без пароля и без администратора) и работает, пока пользователь вошёл в
# систему. Простой после перезагрузки без входа оно не закрывает, зато страховка
# от падений есть всегда и сразу — именно оно остаётся, если SYSTEM не завёлся.
TASK_LOGIN = "my_rpg_tick_login"
# И четвёртое, самое раннее: срабатывает **при входе** в систему, через секунды после
# загрузки. Пятиминутная страховка подняла бы игру за срок до пяти минут, а после
# перезагрузки каждая минута простоя — игроки видят молчащего бота. Если вход в
# систему автоматический (см. `install_autologon.py`), это задание и есть «бот встал
# сам после перезагрузки». Учётные данные ему тоже не нужны: он работает, пока
# пользователь вошёл, — то есть ровно тогда, когда срабатывает вход.
TASK_LOGON = "my_rpg_bot_logon"
# Старое задание, поставленное раньше: оно срабатывало только при входе в систему, и
# рядом с новым было бы лишним (два прохода вместо одного).
OLD_TASKS = ("my_rpg_watchdog_tick",)
# У каждой работы — своё имя в следе пуска: одним именем нельзя ответить на главный
# вопрос, «сторожу подняло задание без входа или запасное, что работает, пока я
# вошёл» — оба писали одинаковую строку.
TASK_TAGS = {TASK_BOOT: "boot", TASK_LOGON: "logon", TASK_TICK: "tick",
             TASK_LOGIN: "tick-login"}
# Все задания, которые знает установщик: по этому списку идут и снятие, и отчёт.
ALL_TASKS = (TASK_BOOT, TASK_LOGON, TASK_TICK, TASK_LOGIN)
TICK_EVERY_MIN = 5
# Безоконный пуск: доводы сторожа (`--ensure`, `--window`, `--trace` и ярлык) знает
# `quiet_task.py`, а задание передаёт только ярлык работы. Так команда задания
# коротка (у `schtasks` на неё 261 знак) и её не надо собирать из строк по месту.
QUIET_TASK = ROOT / "scripts" / "quiet_task.py"
# Задание от имени SYSTEM получает такую защиту, что обычный пользователь его даже
# не видит («Отказано в доступе» на запрос), а значит и наш `--status`, и сам
# владелец не могут ни посмотреть состояние, ни запустить его руками. Отсюда
# отдельная команда: она раздаёт права на чтение и запуск всем пользователям.
# SYSTEM и администраторы остаются полными хозяевами (GA), остальные получают GRGX:
# читать и запускать, но не менять.
TASK_ACL = "D:(A;;GA;;;SY)(A;;GA;;;BA)(A;;GRGX;;;BU)"
ACCESS_DENIED_WORDS = ("отказ", "denied", "access is")


def task_action(name, alien_user=False) -> str:
    """Команда задания: `pythonw` плюс безоконный пуск плюс ярлык работы.

    Ни `cmd.exe`, ни `start` — окно давали именно они. Ярлык («boot», «tick»,
    «tick-login») задание передаёт доводом: из него `quiet_task.py` берёт и доводы
    для сторожа, и `--trace-tag`, чтобы по следу пуска было видно, кто пускал.

    `alien_user` — задание чужой учётной записи (SYSTEM): её `%APPDATA%` чужой, и
    библиотек проекта там нет — отсюда явный путь к `site-packages`, иначе задание
    падает на первом же импорте. Путь короткий (только `site-packages`, без площадки
    целиком): командная строка задания у `schtasks` ограничена 261 знаком.
    """
    tag = TASK_TAGS.get(name, name)
    parts = ['"{}"'.format(pythonw()), '"{}"'.format(QUIET_TASK)]
    if alien_user:
        paths = quiet_task.project_libs()
        if paths:
            parts += ["--libs", '"{}"'.format(os.pathsep.join(str(p) for p in paths[1:]))]
    parts.append(tag)
    return " ".join(parts)


def clean_wrappers() -> list:
    """Убрать обёртки `.bat`, оставшиеся от прежней схемы: их работу делает код.

    Своё удаляем по первой строке («Run by Task Scheduler») — файл с таким же
    именем, но чужим содержимым трогать нельзя, его мог положить кто угодно.
    """
    gone = []
    for name in (TASK_BOOT, TASK_TICK, TASK_LOGIN):
        path = ROOT / "scripts" / "task_{}.bat".format(
            TASK_TAGS.get(name, name).replace("-", "_"))
        try:
            head = path.read_text(encoding="ascii", errors="replace")[:40]
        except OSError:
            continue
        if "Run by Task Scheduler" in head:
            path.unlink()
            gone.append(path.name)
    return gone


def task_schedule(name) -> str:
    """Когда задание просыпается: при старте системы, при входе пользователя или
    раз в пять минут."""
    if name == TASK_BOOT:
        return "onstart"
    if name == TASK_LOGON:
        return "onlogon"
    return "minute"


def create_args(name, user=None, password=None, wrapper=None, logged_on=False) -> list:
    """Аргументы `schtasks /create` для задания. Отдельной функцией — её проверяет тест.

    `user=None` — задание от имени SYSTEM: пароля не нужно, но нужен админ.
    `logged_on=True` — без учётных данных вовсе: задание работает, пока пользователь
    вошёл в систему, зато ставится обычной консолью.

    `wrapper` — необязательная подмена команды задания: сюда можно передать и путь
    к готовому `.bat`, и любую строку. Без неё команду собирает `task_action`.
    """
    if wrapper is None:
        wrapper = task_action(name, alien_user=(user is None and not logged_on))
    args = ["schtasks", "/create", "/tn", name, "/tr", wrapper,
            "/sc", task_schedule(name), "/f"]
    if task_schedule(name) == "minute":
        args += ["/mo", str(TICK_EVERY_MIN)]
    if logged_on:
        return args
    if user is None:
        args += ["/ru", "SYSTEM"]
    else:
        args += ["/ru", user, "/rp", password or ""]
    return args


def current_user() -> str:
    domain = os.environ.get("USERDOMAIN") or ""
    name = os.environ.get("USERNAME") or getpass.getuser()
    return "{}\\{}".format(domain, name) if domain else name


def same_user(left, right) -> bool:
    r"""Один ли это хозяин: домен («MSI\kompek» — «kompek») и регистр прощаем.

    Windows в одном месте отвечает коротким именем, в другом — с доменом, а в
    русской сборке ещё и словом «СИСТЕМА» вместо `SYSTEM`. Сравнивать строку в строку
    значило бы каждый раз решать, что хозяин чужой, и на каждом запуске гадать.
    """
    def short(value):
        return (value or "").split("\\")[-1].strip().casefold()

    return bool(short(left)) and short(left) == short(right)


def task_owner(name):
    """Чей сейчас задание: имя владельца, «?» — видно, но не разобрать, None — нет."""
    info = task_info(name)
    if not info or info.get("hidden"):
        return None
    return (info.get("user") or "").strip() or "?"


def is_elevated() -> bool:
    """Мы запущены с правами администратора? Задание «при запуске системы» — только так.

    `schtasks /create /sc onstart` (и `/sc onlogon`) обычному пользователю отвечает
    «Отказано в доступе», а `/sc minute` — можно (проверено 16.09). Без прав установка
    вышла бы половинчатой и самой плохой: страховка падений есть, а после перезагрузки
    до входа игру поднимать некому — то есть дыра, ради которой всё и делалось, осталась
    бы открытой, и снаружи это никак не заметно.
    """
    if os.name != "nt":
        return bool(getattr(os, "geteuid", lambda: 1)() == 0)
    import ctypes
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def clear_alien(user) -> bool:
    """Убрать задания чужого хозяина, чтобы свои встали на их место.

    Windows отдаёт задание только тому, кто его поставил. Пока на машине стоят
    задания от SYSTEM (или от старой учётной записи), обычной консолью их не
    переписать — и получилось бы два хозяина у одной игры: SYSTEM поднимает свою
    копию, а наша её не открывает («отказано в доступе» читается как «жива») и свою
    не поднимает. Поэтому чужое снимаем **до** того, как ставить своё, а не поверх.
    """
    stuck = []
    for name in (TASK_BOOT, TASK_TICK):
        owner = task_owner(name)
        if not owner or owner == "?" or same_user(owner, user):
            continue
        print("[=] задание {} стоит от имени {} — снимаю, чтобы поставить от имени {}".format(
            name, owner, user))
        code, out, err = run_tool(["schtasks", "/delete", "/tn", name, "/f"])
        if code == 0:
            continue
        print("[!] снять {} не вышло: {}".format(name, (err or out).strip()))
        stuck.append(name)
    if stuck:
        print("[!] задания {} остались за чужим хозяином: игру поднимал бы он, а не ты".format(
            ", ".join(stuck)))
        print("    нужен один запуск из консоли администратора:")
        print("        python scripts/install_tasks.py --drop-alien")
        return False
    return True


def alien_game():
    """Игра, поднятая не нами: (PID, чей) · чей = None — имени спросить не удалось.

    Игры нет или она наша — None. `None` вместо имени — это как раз SYSTEM и службы:
    Windows про них имени не отдаёт, и именно так выглядит чужая копия.
    """
    pid = read_pid(BOT_PID_PATH)
    if not pid or not pid_alive(pid):
        return None
    owner = process_owner(pid)
    if owner and same_user(owner, current_user()):
        return None
    return pid, owner


def stop_alien_game() -> bool:
    """Погасить игру, поднятую чужим хозяином: свою она заменить не даст.

    Нужно ровно затем, чтобы смена хозяина была полной: без этого новая страховка
    нашла бы живой процесс (чужой на чтение не открывается — значит жив) и никогда
    не подняла бы свою копию.
    """
    found = alien_game()
    if not found:
        return False
    pid, owner = found
    if owner:
        print("[=] игру поднял {} (PID {}) — гашу, чтобы её поднял ты".format(owner, pid))
    else:
        print("[=] хозяина игры (PID {}) разобрать не вышло — у служб и SYSTEM имени не "
              "спросить: это и есть чужая копия. Гашу, чтобы поднялась твоя".format(pid))
    code, out, err = run_tool(["taskkill", "/F", "/PID", str(pid)])
    if code != 0:
        print("[!] погасить не вышло: {}".format((err or out).strip()))
        return False
    print("[-] игра погашена: новая поднимется уже от твоего имени")
    return True


def drop_alien(args) -> int:
    """Снять задания чужого хозяина и его копию игры. Нужны права администратора.

    Это шаг, который Windows не даёт сделать обычной консолью, и единственный способ
    перевести задания туда, где им место, — на учётную запись владельца.
    """
    gone = 0
    for name in (TASK_BOOT, TASK_TICK):
        owner = task_owner(name)
        if not owner:
            print("[=] задания {} нет".format(name))
            continue
        if same_user(owner, current_user()):
            print("[=] задание {} уже от имени {} — не трогаю".format(name, owner))
            continue
        code, out, err = run_tool(["schtasks", "/delete", "/tn", name, "/f"])
        if code != 0:
            print("[!] снять {} (от имени {}) не вышло: {}".format(
                name, owner, (err or out).strip()))
            print("    запускать надо из консоли администратора")
            return 1
        print("[-] задание снято: {} (было от имени {})".format(name, owner))
        gone += 1
    if stop_alien_game():
        gone += 1
    print("[=] чужих заданий и не было" if not gone else "")
    print_status()
    print("\nДальше — поставить свои: bot_tasks.bat от имени администратора "
          "(спросит пароль Windows один раз)")
    return 0


def install_logged_on(args) -> int:
    """Страховка без прав и без пароля: задание работает, пока пользователь вошёл.

    Простой после перезагрузки до входа оно не закрывает — это дело `--system` или
    пароля; зато оно ставится всегда и сразу, и именно оно остаётся последней
    ниткой, если первые два пути не сложились.
    """
    for name in clean_wrappers():
        print("[-] старая обёртка снята: {} (её работу теперь делает quiet_task.py)".format(name))
    print("[+] задание запускает: {} (без окна, «--ensure --window {}»)".format(
        task_action(TASK_LOGIN), DEFAULT_WINDOW))
    code, out, err = run_tool(create_args(TASK_LOGIN, logged_on=True))
    if code != 0:
        print("[!] задание {} не создалось: {}".format(TASK_LOGIN, err or out))
        return 1
    print("[+] задание: {} (раз в {} мин, пока пользователь вошёл в систему)".format(
        TASK_LOGIN, TICK_EVERY_MIN))
    # «При входе» — самый ранний момент без пароля и без прав: с автовходом именно
    # оно поднимает игру через секунды после загрузки, а не за срок до пяти минут.
    if install_logon_task() != 0:
        print("[=] задание {} не поставлено: «при входе» обычному пользователю ставить "
              "нельзя.\n    без него игра поднимется пятиминутной страховкой — медленнее, "
              "но тоже без тебя".format(TASK_LOGON))
    print("    простой после перезагрузки до входа это не закрывает: для него нужны "
          "автовход (scripts/install_autologon.py) или пароль")
    print()
    print_status()
    return 0


def install(args) -> int:
    if args.logged_on:
        return install_logged_on(args)
    if not args.system and not is_elevated():
        print("[!] нужны права администратора: задание «при запуске системы» Windows "
              "ставить обычному пользователю не даёт («Отказано в доступе»), а без него "
              "игру после перезагрузки до входа поднимать некому")
        print("    запусти так же, но от имени администратора: правый клик по bat →"
              " «Запуск от имени администратора», либо из консоли администратора:")
        print("        python scripts/install_tasks.py --install")
        return 2
    for name in clean_wrappers():
        print("[-] старая обёртка снята: {} (её работу теперь делает quiet_task.py)".format(name))
    print("[+] задание запускает: {} (без окна, «--ensure --window {}»)".format(
        task_action(TASK_BOOT), DEFAULT_WINDOW))
    for old in OLD_TASKS:
        code, _, _ = run_tool(["schtasks", "/query", "/tn", old])
        if code == 0:
            run_tool(["schtasks", "/delete", "/tn", old, "/f"])
            print("[-] старое задание снято: {} (оно ждало входа в систему)".format(old))
    password = None
    user = None
    if args.system:
        print("[=] ставлю от имени SYSTEM: пароль не нужен, но нужны права администратора")
    else:
        user = args.user or current_user()
        print("[=] ставлю от имени {}: пароль нужен один раз, чтобы задание работало "
              "без входа".format(user))
        password = args.password or getpass.getpass("    пароль Windows (не отображается): ")
        if not password:
            print("[!] пароль пустой — задание без входа работать не будет")
            return 2
        # Чужое задание снимаем до своего: поверх него оно не встанет, а два хозяина
        # у одной игры — это две копии, из которых мы видим только свою.
        if not clear_alien(user):
            return 2
    # Страховку «пока вошёл» оставляем: она дублирует работу, но проверок не боится
    # (`--ensure` ничего не делает дважды), а если задание без входа почему-то не
    # сработает — оно последняя нитка. Такой случай уже был: задания от SYSTEM
    # стояли, но не пускались, и игру держало ровно это задание.
    code, _, _ = run_tool(["schtasks", "/query", "/tn", TASK_LOGIN])
    if code == 0:
        print("[=] запасное задание {} остаётся: работает, пока ты вошёл, и молчит, "
              "когда всё в порядке".format(TASK_LOGIN))
    created = 0
    # Задание «при входе» идёт тем же пакетом: без него после перезагрузки игру
    # поднимает только пятиминутная страховка — работает, но с задержкой.
    install_logon_task()
    for name in (TASK_BOOT, TASK_TICK):
        code, out, err = run_tool(create_args(name, user=user, password=password))
        if code != 0:
            print("[!] задание {} не создалось: {}".format(
                name, err or out or "schtasks отказал"))
            print("    если отказ про права — запусти из консоли администратора "
                  "или используй --system")
            continue
        owner = task_owner(name)
        if owner and owner != "?" and not same_user(owner, user):
            print("[!] задание {} поставлено, но от имени {} — ожидал {}: значит своё "
                  "чужое не переписало".format(name, owner, user))
            continue
        print("[+] задание: {} ({}){}".format(
            name, "при запуске системы" if name == TASK_BOOT
            else "раз в {} мин".format(TICK_EVERY_MIN),
            " · от имени {}".format(owner) if owner and owner != "?" else ""))
        created += 1
    print()
    print_status()
    if created and not args.system:
        print("\nЗадание работает без входа в систему, пока учётные данные не менялись:\n"
              "если сменишь пароль Windows — повтори установку.")
    return 0 if created == len((TASK_BOOT, TASK_TICK)) else 1


def install_logon_task() -> int:
    """Задание «при входе в систему»: без учётных данных, но требует прав.

    Пятиминутная страховка поднимет игру и без него, но до пяти минут — а после
    перезагрузки это молчание в чате. Вход в систему — самый ранний момент, когда
    игра может встать без пароля и без прав на запуск от чужого имени.
    """
    code, out, err = run_tool(create_args(TASK_LOGON, logged_on=True))
    if code != 0:
        return 1
    print("[+] задание: {} (при входе в систему, без учётных данных)".format(TASK_LOGON))
    return 0


def remove(args) -> int:
    gone = 0
    for name in ALL_TASKS + OLD_TASKS:
        code, _, _ = run_tool(["schtasks", "/query", "/tn", name])
        if code != 0:
            continue
        code, out, err = run_tool(["schtasks", "/delete", "/tn", name, "/f"])
        if code == 0:
            print("[-] задание снято: {}".format(name))
            gone += 1
        else:
            print("[!] не снялось {}: {}".format(name, err or out))
    if not gone:
        print("[=] заданий и не было")
    print("Автозагрузка и питание — отдельно: python scripts/install_autostart.py --status")
    return 0


def task_info(name):
    """Сведения о задании от PowerShell: имена свойств там английские и не зависят
    от языка Windows, а разбор русского вывода `schtasks /query` ломался бы на любой
    другой локали.

    Отдельно возвращается `{"hidden": True}`: задание есть, но обычному
    пользователю его не видно (так бывает сразу после установки от SYSTEM) —
    сказать в отчёте «нет» значило бы соврать в самую неудобную сторону.
    """
    script = ("$t = Get-ScheduledTask -TaskName '{name}' -ErrorAction SilentlyContinue; "
              "if (-not $t) {{ 'нет'; exit }}; "
              "$i = $t | Get-ScheduledTaskInfo; "
              "'{{0}}|{{1}}|{{2}}|{{3}}|{{4}}' -f $t.State, $t.Principal.UserId, "
              "$i.LastRunTime, $i.LastTaskResult, $i.NextRunTime").format(name=name)
    code, out, err = run_tool(["powershell", "-NoProfile", "-Command", script])
    if code == 0 and out and out.strip() != "нет":
        parts = out.strip().split("|")
        if len(parts) >= 5:
            return {"state": parts[0], "user": parts[1], "last": parts[2],
                    "result": parts[3], "next": parts[4]}
    code, out, err = run_tool(["schtasks", "/query", "/tn", name])
    if code == 0:
        # Виден без разбора полей — считаем его живым, а подробности сообщит PowerShell,
        # когда права на задание раздадут.
        return {"state": "есть", "user": "?", "last": "?", "result": "?", "next": "?"}
    text = ((out or "") + (err or "")).lower()
    if any(word in text for word in ACCESS_DENIED_WORDS):
        return {"hidden": True}
    return None


def open_access(args) -> int:
    """Раздать на задания чтение и запуск: чтобы `--status` и ручной пуск работали
    без прав администратора. Нужен админ — защита заданий SYSTEM иначе не снимается."""
    script = "$svc = New-Object -ComObject Schedule.Service; $svc.Connect(); $f = $svc.GetFolder('\\'); "
    for name in (TASK_BOOT, TASK_TICK):
        script += ("$t = $f.GetTask('{n}'); "
                   "$t.SetSecurityDescriptor('{acl}', 0); "
                   "'{n}: права открыты' | Write-Output; ").format(n=name, acl=TASK_ACL)
    code, out, err = run_tool(["powershell", "-NoProfile", "-Command", script])
    if code != 0:
        print("[!] не удалось раздать права: {}".format(err or out or "PowerShell отказал"))
        print("    запускать надо из консоли администратора")
        return 1
    print(out.strip() or "[+] права на задания открыты")
    print("    теперь их видно без прав: python scripts/install_tasks.py --status")
    return 0


def print_status():
    print("--- задания Windows ---")
    hidden = 0
    for name in ALL_TASKS:
        info = task_info(name)
        if not info:
            print("{}: нет".format(name))
            continue
        if info.get("hidden"):
            hidden += 1
            print("{}: есть, но не видно без прав администратора".format(name))
            continue
        print("{}: {} · от имени {} · последний запуск {} ({}) · следующий {}".format(
            name, info["state"] or "?", info["user"] or "?",
            info["last"] or "не было", info["result"] or "?",
            info["next"] or "не назначен"))
    if hidden:
        print("чтобы задания были видны и запускались без прав: "
              "python scripts/install_tasks.py --open-access (из консоли администратора)")
    for name in ALL_TASKS:
        print("запуск {}: {}".format(TASK_TAGS.get(name, name), task_action(name)))
    print("окно сторожа: {}".format(window_state(DEFAULT_WINDOW)))


def run_now(args) -> int:
    names = [TASK_BOOT, TASK_TICK] if args.run == "both" else [
        TASK_BOOT if args.run == "boot" else TASK_TICK]
    for name in names:
        info = task_info(name)
        if not info:
            print("[!] задания {} нет — сначала --install".format(name))
            return 1
        if info.get("hidden"):
            print("[!] задание {} есть, но запустить его без прав администратора нельзя: "
                  "python scripts/install_tasks.py --open-access".format(name))
            return 1
        code, out, err = run_tool(["schtasks", "/run", "/tn", name])
        if code != 0:
            print("[!] запуск {} не удался: {}".format(name, err or out))
            return 1
        print("[+] задание {} запущено вручную — смотри logs/ops/watchdog.log".format(name))
    return 0


def diagnose(args) -> int:
    """Подробности задания: триггеры, условия и итог последнего запуска.

    Нужны ровно тогда, когда задание «не работает непонятно почему»: без этих полей
    не видно ни того, ждало ли оно входа, ни того, отказывалось ли пускаться от
    батарей, ни того, чем закончился последний пуск.
    """
    script = (
        "foreach ($n in '{boot}','{tick}','{login}') {{ "
        "$t = Get-ScheduledTask -TaskName $n -ErrorAction SilentlyContinue; "
        "if (-not $t) {{ \"$n`: нет\"; continue }}; "
        "$i = $t | Get-ScheduledTaskInfo; "
        "\"$n`: состояние=$($t.State) от=$($t.Principal.UserId) "
        "логин=$($t.Principal.LogonType) уровень=$($t.Principal.RunLevel) \"; "
        "\"$n`: последний запуск=$($i.LastRunTime) итог=$($i.LastTaskResult) "
        "следующий=$($i.NextRunTime) всего=$($i.NumberOfMissedRuns) пропусков\"; "
        "\"$n`: от батарей=$($t.Settings.DisallowStartIfOnBatteries) "
        "стоп при батарее=$($t.Settings.StopIfGoingOnBatteries) "
        "простой=$($t.Settings.RunOnlyIfIdle) недопустимый лимит=$($t.Settings.ExecutionTimeLimit) \"; "
        "foreach ($tr in $t.Triggers) {{ \"$n`: триггер $($tr.CimClass.CimClassName) "
        "старт=$($tr.StartBoundary) повтор=$($tr.Repetition.Interval) интервал=$($tr.Repetition.Duration)\" }}; "
        "$a = $t.Actions[0]; \"$n`: действие $($a.Execute) $($a.Arguments) в $($a.WorkingDirectory)\"; "
        "}}").format(boot=TASK_BOOT, tick=TASK_TICK, login=TASK_LOGIN)
    code, out, err = run_tool(["powershell", "-NoProfile", "-Command", script])
    if code != 0 and not out:
        print("[!] диагностика не прошла (нужны права?): {}".format(err or "PowerShell молчит"))
        return 1
    for line in out.splitlines():
        if line.strip():
            print(line.strip())
    return 0


def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        description="Задания Windows для бота и сторожа (без автовхода)")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--install", action="store_true",
                       help="поставить оба задания (boot и tick)")
    group.add_argument("--remove", action="store_true", help="снять задания")
    group.add_argument("--status", action="store_true", help="показать состояние")
    group.add_argument("--run", choices=["boot", "tick", "both"],
                       help="выполнить задание сейчас (проверка)")
    group.add_argument("--logged-on", action="store_true",
                       help="страховка без прав: задание работает, пока пользователь вошёл")
    group.add_argument("--diagnose", action="store_true",
                       help="досказать то, что видно только с правами: условия, триггеры, итог запуска")
    group.add_argument("--drop-alien", action="store_true",
                       help="снять задания чужого хозяина (и его копию игры) — шаг перед "
                            "переездом на свою учётную запись")
    parser.add_argument("--open-access", action="store_true",
                        help="раздать на задания чтение и запуск (нужен админ); "
                             "можно вместе с другой командой")
    parser.add_argument("--system", action="store_true",
                        help="от имени SYSTEM (нужны права администратора)")
    parser.add_argument("--user", default=None,
                        help="учётная запись для задания (по умолчанию текущая)")
    parser.add_argument("--password", default=None,
                        help="пароль Windows (без него спросит; лучше не передавать "
                             "в командной строке)")
    return parser.parse_args(argv)


def main(argv=None) -> int:
    args = parse_args(argv)
    # Права на задания раздаём первыми: после этого остальные команды видят их без
    # прав администратора, а один запрос прав — лучше трех.
    if args.open_access and open_access(args) != 0:
        return 1
    if args.drop_alien:
        return drop_alien(args)
    if args.remove:
        return remove(args)
    if args.install or args.logged_on:
        return install(args)
    if args.run:
        return run_now(args)
    if args.diagnose:
        return diagnose(args)
    print_status()
    return 0


if __name__ == "__main__":
    sys.exit(main())
