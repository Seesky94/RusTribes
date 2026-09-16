#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Автовход в систему: после перезагрузки бот встаёт сам, без ввода пароля.

Зачем. Всё, что ставит `install_tasks.py` и автозагрузка, работает **после входа** в
систему: Windows стоит на экране входа, и пока никто не вошёл, игру поднимать некому.
Домашний компьютер — сервер, и этот экран входа и есть главная дыра: перезагрузка
(обновления Windows, свет, перезапуск руками) утром — и бот лежит до вечера, пока
владелец не придёт и не введёт пароль.

Как закрываем. Два ключа в `HKLM\\SOFTWARE\\Microsoft\\Windows NT\\CurrentVersion\\
Winlogon` — `AutoAdminLogon=1` и имя учётной записи в `DefaultUserName` (домен —
имя машины). Тогда Windows входит сама сразу после загрузки, и всё, что ждало входа
(в том числе задание «при входе», см. `TASK_LOGON` в `install_tasks.py`), начинает
работать само.

Пароль. `--blank-password` снимает с учётной записи пароль совсем (`net user <кто>
\"\"`), и тогда значение `DefaultPassword` не нужно: вводить нечего. Если пароль
остаётся (без этого флага), он ложится в `DefaultPassword` — тоже работает, но
хранится в реестре открытым текстом.

Чем платим — надо сказать вслух. Пустой пароль — это пустой пароль: любой, кто
подойдёт к компьютеру, войдёт в систему администратором, и пароля у него никто не
спросит. Для сети это всё же закрыто: Windows по умолчанию запрещает сетевой вход
по пустому паролю (`LimitBlankPasswordUse=1`), и `--status` показывает это значение.
Запирать экран на ночь (`Win+L`) с пустым паролем смысла нет — разблокировка ни о чём
не спросит; защита теперь только физическая — дверь. Если это не устраивает,
запустите `--off`, поставьте пароль обратно (`net user <кто> <пароль>`) и запустите
`--install` без `--blank-password`: машина будет входить сама, а пароль останется.

Нужны права администратора: без них ни `Winlogon`, ни `net user` не тронуть.

Запуск:
    python scripts/install_autologon.py --status                       # что стоит сейчас
    python scripts/install_autologon.py --install --blank-password     # вход без пароля
    python scripts/install_autologon.py --install                      # вход с паролем в реестре
    python scripts/install_autologon.py --off                          # вернуть экран входа
"""
import argparse
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from install_autostart import run_tool  # noqa: E402  (путь добавляется выше)

WINLOGON = r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Winlogon"
BLANK_PASSWORD_POLICY = r"SYSTEM\CurrentControlSet\Control\Lsa"
WINLOGON_KEYS = ("AutoAdminLogon", "DefaultUserName", "DefaultDomainName", "DefaultPassword")


def is_elevated() -> bool:
    """Мы с правами администратора? Ни `Winlogon`, ни учётную запись иначе не тронуть."""
    if os.name != "nt":
        return bool(getattr(os, "geteuid", lambda: 1)() == 0)
    import ctypes
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def current_user() -> str:
    domain = os.environ.get("USERDOMAIN") or ""
    name = os.environ.get("USERNAME") or ""
    # Для Winlogon домен — это **имя машины**, а не домен учётной записи: у локальной
    # учётки «MSI\kompek» в DefaultDomainName должно стоять «MSI».
    return name or domain


def machine_name() -> str:
    return os.environ.get("COMPUTERNAME") or "."


def read_winlogon() -> dict:
    """Что стоит в реестре сейчас: значения из `Winlogon` (в 64-битном виде)."""
    import winreg
    keys = {}
    access = winreg.KEY_READ | getattr(winreg, "KEY_WOW64_64KEY", 0)
    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, WINLOGON, 0, access) as key:
        for name in WINLOGON_KEYS:
            try:
                keys[name] = winreg.QueryValueEx(key, name)[0]
            except FileNotFoundError:
                keys[name] = None
    return keys


def write_winlogon(values) -> None:
    """Записать значения `Winlogon`. `None` — значение удалить."""
    import winreg
    access = winreg.KEY_SET_VALUE | getattr(winreg, "KEY_WOW64_64KEY", 0)
    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, WINLOGON, 0, access) as key:
        for name, value in values.items():
            if value is None:
                try:
                    winreg.DeleteValue(key, name)
                except FileNotFoundError:
                    pass
            else:
                winreg.SetValueEx(key, name, 0, winreg.REG_SZ, str(value))


def blank_password_policy() -> str:
    """«Ограничить использование пустых паролей только входом за консолью» (1 = да)."""
    import winreg
    access = winreg.KEY_READ | getattr(winreg, "KEY_WOW64_64KEY", 0)
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, BLANK_PASSWORD_POLICY, 0, access) as key:
            return str(winreg.QueryValueEx(key, "LimitBlankPasswordUse")[0])
    except OSError:
        return "(нет значения — Windows считает его включённым)"


def password_required(user) -> str:
    """Спрашивает ли Windows пароль у этой учётной записи: строкой из `net user`."""
    code, out, err = run_tool(["net", "user", user])
    text = (out or "") + (err or "")
    if code != 0:
        return "(не разобрать: {})".format(text.strip()[:60])
    for line in text.splitlines():
        if "Требуется пароль" in line or "Password required" in line:
            # Значение стоит в конце строки (сама подпись локализована), а двоеточия
            # в ней может не быть вовсе.
            return line.split()[-1].strip()
    return "(нет строки)"


def clear_password(user) -> bool:
    """Снять пароль совсем: `net user <учётка> \"\"`.

    Пустая строка доводом — это и есть «пароль пуст»; `net` в этом случае пишет
    «Команда выполнена успешно» и снимает и требование пароля.
    """
    # Два флага, а не один, и это выяснилось на живой системе: от одной пустой строки
    # пароль очищается (`Последний пароль задан` обновляется), а признак «Требуется
    # пароль» остаётся `Yes` — и экран входа всё равно показывает поле пароля.
    code, out, err = run_tool(["net", "user", user, "", "/passwordreq:no"])
    if code != 0:
        print("[!] пароль снять не вышло: {}".format((err or out).strip()[:200]))
        return False
    print("[-] пароль снят и требование пароля отключено: у учётной записи {} пароля нет"
          .format(user))
    return True


def status(args) -> int:
    keys = read_winlogon()
    print("--- вход в систему ---")
    auto = (keys.get("AutoAdminLogon") or "").strip()
    print("автовход: {} ({})".format(
        "включён" if auto == "1" else "выключен" if auto in ("0", "") else "непонятно",
        "AutoAdminLogon={!r}".format(auto)))
    print("учётная запись: {}\\{}".format(keys.get("DefaultDomainName") or machine_name(),
                                          keys.get("DefaultUserName") or current_user()))
    stored = keys.get("DefaultPassword")
    print("пароль в реестре: {}".format(
        "хранится" if stored else
        "пустое значение — вход без пароля" if stored == "" and auto == "1" else
        "хранится" if stored == "" else "нет"))
    user = current_user()
    print("пароль у учётки {}: требуется = {}".format(user, password_required(user)))
    policy = blank_password_policy()
    print("сетевой вход по пустому паролю: " + (
        "запрещён (LimitBlankPasswordUse=1)" if policy == "1"
        else "разрешён (LimitBlankPasswordUse={})".format(policy)))
    return 0


def install(args) -> int:
    if not is_elevated():
        print("[!] нужны права администратора: ни Winlogon, ни учётную запись без них "
              "не тронуть")
        print("    правый клик по bot_tasks.bat → «Запуск от имени администратора»,")
        print("    либо из консоли администратора:")
        print("        python scripts/install_autologon.py --install"
              + (" --blank-password" if args.blank_password else ""))
        return 2
    user = args.user or current_user()
    if args.blank_password and not clear_password(user):
        return 1
    values = {"AutoAdminLogon": "1", "DefaultUserName": user,
              "DefaultDomainName": machine_name()}
    # С пустым паролем вводить нечего — значение в реестре только вводило бы в
    # заблуждение (и осталось бы там открытым текстом).
    if args.blank_password or args.password:
        # Пустое значение пишем нарочно: и «значения нет», и «значение пусто»
        # встречаются в описаниях автовхода, а лишнее пустое значение не мешает
        # ничего — оно и есть тот пароль, который вводить не нужно.
        values["DefaultPassword"] = args.password or ""
    else:
        values["DefaultPassword"] = None
    write_winlogon(values)
    print("[+] автовход включён: {} входит сам (машина {})".format(user, machine_name()))
    if not args.blank_password and not args.password:
        print("[!] пароль не передан, а снят он не был: автовход без пароля работать не "
              "будет — машина останется на экране входа")
        print("    либо запусти с --blank-password, либо передай --password")
    if args.logon_task:
        import install_tasks
        if install_tasks.install_logon_task() != 0:
            print("[=] задание «при входе» не поставлено — игру поднимет пятиминутная "
                  "страховка")
    print()
    return status(args)


def off(args) -> int:
    if not is_elevated():
        print("[!] нужны права администратора")
        return 2
    write_winlogon({"AutoAdminLogon": "0", "DefaultPassword": None})
    print("[-] автовход выключен: Windows снова спросит пароль")
    if password_required(current_user()) == "No":
        print("[!] пароля у учётной записи нет: вход будет без него, но экран входа — "
              "с кнопкой. Верни пароль: net user {} <пароль>".format(current_user()))
    print()
    return status(args)


def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        description="Автовход в систему: бот встаёт после перезагрузки без ввода пароля")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--install", action="store_true", help="включить автовход")
    group.add_argument("--off", action="store_true", help="вернуть экран входа")
    group.add_argument("--status", action="store_true", help="что стоит сейчас")
    parser.add_argument("--blank-password", action="store_true",
                        help="снять пароль с учётной записи совсем (вводить нечего)")
    parser.add_argument("--password", default=None,
                        help="пароль для автовхода (без него и без --blank-password "
                             "автовход с паролем не заработает; лучше не передавать "
                             "в командной строке)")
    parser.add_argument("--user", default=None, help="учётная запись (по умолчанию текущая)")
    parser.add_argument("--logon-task", action="store_true",
                        help="ещё и задание «при входе»: игра встаёт через секунды "
                             "после загрузки, а не за срок до пяти минут")
    return parser.parse_args(argv)


def main(argv=None) -> int:
    args = parse_args(argv)
    if args.off:
        return off(args)
    if args.install:
        return install(args)
    return status(args)


if __name__ == "__main__":
    sys.exit(main())
