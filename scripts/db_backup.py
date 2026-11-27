"""Ежедневный снимок data/game.db в backup/ и отправка в репозиторий.

Снимок снимается через SQLite backup API, поэтому копия консистентна даже
когда бот работает и пишет в базу. Коммит создаётся только если база
действительно изменилась, а в коммит попадает один файл снимка.
"""

import datetime
import os
import sqlite3
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "data", "game.db")
DST = os.path.join(ROOT, "backup", "game.db")
TMP = DST + ".tmp"
LOG = os.path.join(ROOT, "logs", "db_backup.log")


def log(message):
    line = f"{datetime.datetime.now():%Y-%m-%d %H:%M:%S} {message}"
    print(line)
    try:
        os.makedirs(os.path.dirname(LOG), exist_ok=True)
        with open(LOG, "a", encoding="utf-8") as handle:
            handle.write(line + "\n")
    except OSError as error:
        print(f"не удалось записать лог: {error}", file=sys.stderr)


def git(*args):
    result = subprocess.run(
        ["git", "-C", ROOT, *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    return result.returncode, (result.stdout or "") + (result.stderr or "")


def make_snapshot():
    if not os.path.exists(SRC):
        raise FileNotFoundError(f"нет базы: {SRC}")
    os.makedirs(os.path.dirname(DST), exist_ok=True)
    if os.path.exists(TMP):
        os.remove(TMP)
    source = sqlite3.connect("file:" + SRC + "?mode=ro", uri=True)
    target = sqlite3.connect(TMP)
    try:
        source.backup(target)
    finally:
        target.close()
        source.close()
    check = sqlite3.connect(TMP)
    try:
        integrity = check.execute("pragma integrity_check").fetchone()[0]
    finally:
        check.close()
    if integrity != "ok":
        os.remove(TMP)
        raise RuntimeError(f"снимок не прошёл проверку: {integrity}")
    os.replace(TMP, DST)
    return os.path.getsize(DST)


def main():
    log("--- старт ---")
    try:
        size = make_snapshot()
    except Exception as error:
        log(f"ОШИБКА снимка: {error}")
        return 1
    log(f"снимок готов: {size} байт")

    code, out = git("add", "-f", "backup/game.db")
    if code != 0:
        log(f"ОШИБКА git add: {out.strip()}")
        return 1

    code, _ = git("diff", "--cached", "--quiet", "--", "backup/game.db")
    if code == 0:
        log("база не изменилась, коммит не нужен")
        return 0

    message = f"Обновить снимок базы за {datetime.date.today():%d.%m.%Y}"
    code, out = git("commit", "--only", "-m", message, "--", "backup/game.db")
    if code != 0:
        log(f"ОШИБКА git commit: {out.strip()}")
        return 1
    log("коммит создан")

    code, out = git("push", "origin", "HEAD")
    if code != 0:
        log("push отклонён, пробую подтянуть изменения и повторить")
        git("pull", "--rebase", "--autostash")
        code, out = git("push", "origin", "HEAD")
        if code != 0:
            log(f"ОШИБКА git push: {out.strip()}")
            return 1
    log("снимок отправлен в репозиторий")
    log("--- готово ---")
    return 0


if __name__ == "__main__":
    sys.exit(main())
