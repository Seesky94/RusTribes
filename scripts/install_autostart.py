# -*- coding: utf-8 -*-
"""Автозапуск сторожа после входа в Windows и разбор состояния бота.

Что делает (всё — без прав администратора):

  * `--install` кладёт `my_rpg_watchdog.bat` в папку «Автозагрузка» текущего
    пользователя: после входа в систему сторож поднимается сам и поднимает бота,
    если тот лежит;
  * `--sleep-off` запрещает сон, гибернацию и отключение диска при работе от
    сети: уснувший компьютер для игроков неотличим от упавшего бота;
  * `--task` заводит задание планировщика раз в пять минут — «сторож для
    сторожа». Задание поднимет сторожа, если тот умер, и ничего не делает, пока
    сторож жив (живой сторож сам отвечает на проверку);
  * `--status` показывает, что где стоит и как давно стучался бот.

Чего этот скрипт не делает и почему. **Автовход в систему.** Автозагрузка
срабатывает после входа, а после перезагрузки Windows стоит на экране входа:
пока никто не вошёл, бот не поднимется вообще. Автовход требует прав
администратора и хранит пароль в системе, поэтому это осознанный шаг владельца —
команды для него печатаются в отчёте, но ничего не выполняется молча.

Запуск:
    python scripts/install_autostart.py --status
    python scripts/install_autostart.py --install --sleep-off
    python scripts/install_autostart.py --remove
"""
import argparse
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

# Сторож и установщик живут рядом в `scripts/`, где нет __init__.py: импорт идёт
# по пути, а не по пакету. Проверки состояния берём у сторожа, чтобы «бот жив»
# означало в отчёте то же самое, что и в его собственном решении.
from watchdog import (  # noqa: E402  (путь добавляется выше)
    DEFAULT_WINDOW, pid_alive, pulse_age, pythonw, read_pid, window_state,
)
from runtime import (  # noqa: E402
    BOT_HEARTBEAT_PATH, BOT_HOLD_FLAG, BOT_PID_PATH, BOT_VK_PATH,
    WATCHDOG_HEARTBEAT_PATH, WATCHDOG_LOG_PATH, WATCHDOG_PID_PATH,
)

STARTUP_FILE_NAME = "my_rpg_watchdog.bat"
TASK_NAME = "my_rpg_watchdog_tick"
TASK_EVERY_MIN = 5
# Сон, гибернация, остановка диска и гашение монитора: 0 — «никогда».
# Монитор тоже не гаснет: тёмный экран неотличим от спящего компьютера, а владелец
# должен одним взглядом понимать, что машина работает (замок всё равно остаётся).
# (параметр, значение, пояснение). Имя и значение идут отдельными аргументами:
# одной строкой со пробелом `powercfg` ругается на «неправильные параметры».
# Ставим и от сети, и от батарей: ноутбук, забытый на батарее, для игроков
# неотличим от выключенного, поэтому «никогда» должно быть в обоих столбцах.
SLEEP_OFF_SETTINGS = (
    ("standby-timeout-ac", "0", "сон от сети — никогда"),
    ("standby-timeout-dc", "0", "сон от батарей — никогда"),
    ("hibernate-timeout-ac", "0", "гибернация от сети — никогда"),
    ("hibernate-timeout-dc", "0", "гибернация от батарей — никогда"),
    ("disk-timeout-ac", "0", "остановка диска от сети — никогда"),
    ("disk-timeout-dc", "0", "остановка диска от батарей — никогда"),
    ("monitor-timeout-ac", "0", "гашение монитора от сети — никогда"),
    ("monitor-timeout-dc", "0", "гашение монитора от батарей — никогда"),
)

# Псевдоним настройки в `powercfg`: «Отключать экран через» зовётся VIDEOIDLE, а не
# MONITORIDLE. С чужим именем настройка не читалась вовсе, и отчёт молчал именно о
# том, из-за чего тёмный экран легко принять за уснувший компьютер.
MONITOR_ALIAS = "VIDEOIDLE"

# Что проверяем обратным чтением: всё это обязано быть «никогда» (True).
# Гашение монитора тут тоже True, хотя боту оно и не мешает: см. выше — экран нужен
# живым, чтобы работающую машину не путали с уснувшей.
WATCHED_POWER_SETTINGS = (
    ("STANDBYIDLE", "238c9fa8-0aad-41ed-83f4-97be242c8f20", "сон по таймеру", True),
    ("HIBERNATEIDLE", "238c9fa8-0aad-41ed-83f4-97be242c8f20", "гибернация по таймеру", True),
    ("DISKIDLE", "0012ee47-9041-4b5d-9b77-535fba8b1442", "остановка диска", True),
    (MONITOR_ALIAS, "7516b95f-f776-4464-8c53-06167f40cc99", "гашение монитора", True),
)


def run_tool(command):
    """Системная утилита Windows: код возврата, текст, ошибка.

    Вывод `powercfg` и `schtasks` идёт в OEM-кодировке консоли, а не в UTF-8:
    `subprocess(text=True)` на нём падает с UnicodeDecodeError прямо в потоке
    чтения, и настоящий провал команды выглядит как внутренняя ошибка скрипта.
    Поэтому читаем байты и разбираем их сами, с заменой нечитаемого.
    """
    result = subprocess.run(command, capture_output=True)
    encoding = "cp866" if os.name == "nt" else "utf-8"
    out = (result.stdout or b"").decode(encoding, "replace").strip()
    err = (result.stderr or b"").decode(encoding, "replace").strip()
    return result.returncode, out, err


def startup_dir() -> Path:
    appdata = os.environ.get("APPDATA")
    if not appdata:
        return Path.home() / "AppData" / "Roaming" / "Microsoft" / "Windows" / \
            "Start Menu" / "Programs" / "Startup"
    return Path(appdata) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"


def startup_path() -> Path:
    return startup_dir() / STARTUP_FILE_NAME


def launcher_text() -> str:
    """Содержимое .bat — только ASCII: cmd.exe читает файл в OEM-кодировке.

    Запускаем под `pythonw`: у него нет консоли, поэтому на панели не висит лишнее
    окно (сам .bat мелькнёт на долю секунды при входе в систему и закроется).
    """
    return (
        "@echo off\n"
        "rem Start the my_rpg watchdog. Keep this file ASCII-only.\n"
        'cd /d "{root}"\n'
        'start "" "{python}" scripts\\watchdog.py --ensure --window {window}\n'
    ).format(root=ROOT, python=pythonw(), window=DEFAULT_WINDOW)


def install(args) -> int:
    path = startup_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(launcher_text(), encoding="ascii")
    print("[+] автозагрузка: {}\n    {}".format(path, launcher_text().splitlines()[-1]))
    if args.sleep_off:
        sleep_off()
    if args.task:
        add_task()
    print_report()
    print_autologin_hint()
    return 0


def remove(args) -> int:
    path = startup_path()
    if path.exists():
        path.unlink()
        print("[-] автозагрузка убрана: {}".format(path))
    else:
        print("[=] автозагрузки нет: {}".format(path))
    if args.task:
        drop_task()
    return 0


def sleep_off():
    """Компьютер не должен засыпать: спящий ПК = упавший бот."""
    for setting, value, note in SLEEP_OFF_SETTINGS:
        code, out, err = run_tool(["powercfg", "/change", setting, value])
        if code != 0:
            print("[!] питание не изменилось ({}): {}".format(
                note, err or out or "powercfg отказал"))
        else:
            print("[+] питание: {}".format(note))


def add_task():
    """Задание «сторож для сторожа»: раз в 5 минут, от имени текущего пользователя.

    Окно передаём и здесь: если сторож умер и его поднимает задание, расписание
    должно соблюдаться тем же образом, а не только у долгого сторожа.
    """
    command = [pythonw(), str(ROOT / "scripts" / "watchdog.py"), "--ensure",
               "--window", DEFAULT_WINDOW]
    code, out, err = run_tool(
        ["schtasks", "/create", "/tn", TASK_NAME, "/tr", " ".join(command),
         "/sc", "minute", "/mo", str(TASK_EVERY_MIN), "/f"])
    if code != 0:
        print("[!] задание планировщика не создалось (нужны права?): {}".format(
            err or out or "schtasks отказал"))
        return
    print("[+] задание планировщика: {} раз в {} мин".format(TASK_NAME, TASK_EVERY_MIN))


def drop_task():
    code, _, _ = run_tool(["schtasks", "/delete", "/tn", TASK_NAME, "/f"])
    if code == 0:
        print("[-] задание планировщика убрано: {}".format(TASK_NAME))
    else:
        print("[=] задания нет: {}".format(TASK_NAME))


def parse_power_values(text):
    """Из вывода `powercfg /q` берём два значения настройки: от сети и от батарей.

    Строки про минимальное и максимальное значение отбрасываем: они тоже с `0x`,
    и без этого «никогда» легко спутать с границей диапазона. Язык Windows бывает
    русским и английским — ключевые слова смотрим оба.
    """
    values = []
    for line in text.splitlines():
        label, _, value = line.partition(":")
        low = label.lower()
        # Кроме границ диапазона мимо цели идёт и «инкремент возможных настроек»: он
        # тоже с `0x`, и он — первый в выводе, поэтому «никогда» (0) читалось как «1»
        # и отчёт уверял, что компьютер уснёт, когда тот спать не собирался.
        if any(word in low for word in ("минимальн", "максимальн", "инкремент",
                                        "minimum", "maximum", "increment")):
            continue
        value = value.strip()
        if value.lower().startswith("0x"):
            values.append(value)
    if len(values) < 2:
        return None
    return values[0], values[1]


def read_power_setting(alias, subgroup):
    """Текущие значения настройки питания: (от сети, от батарей); None — не прочитать."""
    code, out, _ = run_tool(["powercfg", "/q", "SCHEME_CURRENT", subgroup, alias])
    if code != 0:
        return None
    return parse_power_values(out)


def power_report():
    """Строка «спит ли компьютер» и список бед: True в наборе — за нами обязано быть «никогда»."""
    parts = []
    bad = []
    for alias, subgroup, note, must_be_zero in WATCHED_POWER_SETTINGS:
        got = read_power_setting(alias, subgroup)
        if got is None:
            parts.append("{}: не прочитать".format(note))
            continue
        ac, dc = got
        quiet = int(ac, 16) == 0 and int(dc, 16) == 0
        parts.append("{}: {}".format(note, "никогда" if quiet else "ВКЛЮЧЕНО ({}/{})".format(ac, dc)))
        if must_be_zero and not quiet:
            bad.append(note)
    return " · ".join(parts), bad


def _age_text(path):
    age = pulse_age(path)
    if age is None:
        return "нет отметки"
    return "{} с назад".format(int(age))


def print_report():
    print("\n--- состояние ---")
    print("автозагрузка: {}".format("есть" if startup_path().exists() else "нет"))
    print("окно сторожа: {}".format(window_state(DEFAULT_WINDOW)))
    watchdog_pid = read_pid(WATCHDOG_PID_PATH)
    print("сторож: {} (PID {}, пульс {})".format(
        "работает" if pid_alive(watchdog_pid) else "отдыхает", watchdog_pid,
        _age_text(WATCHDOG_HEARTBEAT_PATH)))
    bot_pid = read_pid(BOT_PID_PATH)
    print("игра: {} (PID {}, пульс {}, ВК {})".format(
        "работает" if pid_alive(bot_pid) else "лежит", bot_pid,
        _age_text(BOT_HEARTBEAT_PATH), _age_text(BOT_VK_PATH)))
    print("работы: {}".format(
        "идут — игру не трогаем ({})".format(BOT_HOLD_FLAG) if BOT_HOLD_FLAG.exists()
        else "нет"))
    power, bad = power_report()
    print("питание: {}".format(power))
    if bad:
        print("[!] компьютер может уснуть ({}): поставить «никогда» — "
              "python scripts/install_autostart.py --install --sleep-off".format(
                  ", ".join(bad)))
    if WATCHDOG_LOG_PATH.exists():
        tail = WATCHDOG_LOG_PATH.read_text(encoding="utf-8", errors="replace").splitlines()[-5:]
        print("последние строки {}:".format(WATCHDOG_LOG_PATH.name))
        for line in tail:
            print("   " + line)


def print_autologin_hint():
    print(
        "\n--- чего не хватает после перезагрузки ---\n"
        "Автозагрузка срабатывает только после входа в систему: если Windows\n"
        "перезагрузилась (обновление, сбой питания) и стоит на экране входа, игра\n"
        "не поднимется сама. Варианты, оба с правами администратора:\n"
        "  1) автовход: Win+R → netplwiz → снять «Требовать ввод имени и пароля»;\n"
        "  2) задание планировщика с «Выполнять вне зависимости от входа» (тогда\n"
        "     пароль хранится в системе).\n"
        "Заодно проверь в BIOS пункт «Restore on AC Power Loss = Power On» — после\n"
        "сбоя питания компьютер должен включаться сам.")


def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        description="Автозапуск сторожа бота (без прав администратора)")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--install", action="store_true", help="поставить в автозагрузку")
    group.add_argument("--remove", action="store_true", help="убрать из автозагрузки")
    group.add_argument("--status", action="store_true", help="показать состояние")
    parser.add_argument("--sleep-off", action="store_true",
                        help="запретить сон и гибернацию от сети")
    parser.add_argument("--task", action="store_true",
                        help="задание планировщика: поднимать сторожа раз в 5 минут")
    return parser.parse_args(argv)


def main(argv=None) -> int:
    args = parse_args(argv)
    if args.remove:
        return remove(args)
    if args.install:
        return install(args)
    # Раньше ключ `--sleep-off` без `--install` молча ничего не делал: обработчика в
    # `main` не было, и отчёт показывал старое состояние как ни в чём не бывало.
    if args.sleep_off:
        sleep_off()
    print_report()
    print_autologin_hint()
    return 0


if __name__ == "__main__":
    sys.exit(main())
