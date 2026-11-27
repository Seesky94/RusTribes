"""Ежедневный снимок data/game.db в отдельную ветку db-backup.

Снимок живёт в ветке db-backup, которая каждый раз перезаписывается одним
коммитом без родителей: master не растёт от ежедневных копий базы.
Снимок снимается через SQLite backup API, поэтому копия консистентна даже
при работающем боте.

Если база не изменилась с прошлого запуска, ветка не перезаписывается.
"""

import datetime
import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "data", "game.db")
LOG = os.path.join(ROOT, "logs", "db_backup.log")
STATE = os.path.join(ROOT, "logs", "db_backup_state.json")
BRANCH = "db-backup"
REMOTE = "origin"


def log(message):
    line = f"{datetime.datetime.now():%Y-%m-%d %H:%M:%S} {message}"
    print(line)
    try:
        os.makedirs(os.path.dirname(LOG), exist_ok=True)
        with open(LOG, "a", encoding="utf-8") as handle:
            handle.write(line + "\n")
    except OSError as error:
        print(f"не удалось записать лог: {error}", file=sys.stderr)


def run(args, cwd, check=True):
    result = subprocess.run(
        args,
        cwd=cwd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if check and result.returncode != 0:
        output = ((result.stdout or "") + (result.stderr or "")).strip()
        raise RuntimeError(f"{' '.join(args)} -> код {result.returncode}: {output}")
    return result


def git_root(*args):
    return run(["git", "-C", ROOT, *args], cwd=ROOT)


def identity():
    name = (git_root("config", "user.name").stdout or "").strip() or "my_rpg backup"
    email = (git_root("config", "user.email").stdout or "").strip() or "backup@localhost"
    return name, email


def remote_url():
    url = (git_root("remote", "get-url", REMOTE).stdout or "").strip()
    if not url:
        raise RuntimeError(f"у репозитория нет remote {REMOTE}")
    return url


def make_snapshot(target):
    if not os.path.exists(SRC):
        raise FileNotFoundError(f"нет базы: {SRC}")
    source = sqlite3.connect("file:" + SRC + "?mode=ro", uri=True)
    destination = sqlite3.connect(target)
    try:
        source.backup(destination)
    finally:
        destination.close()
        source.close()

    check = sqlite3.connect(target)
    try:
        integrity = check.execute("pragma integrity_check").fetchone()[0]
    finally:
        check.close()
    if integrity != "ok":
        raise RuntimeError(f"снимок не прошёл проверку: {integrity}")

    digest = hashlib.sha256()
    with open(target, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return os.path.getsize(target), digest.hexdigest()


def previous_digest():
    try:
        with open(STATE, "r", encoding="utf-8") as handle:
            return json.load(handle).get("sha256")
    except (OSError, ValueError):
        return None


def save_state(digest, commit):
    try:
        os.makedirs(os.path.dirname(STATE), exist_ok=True)
        with open(STATE, "w", encoding="utf-8") as handle:
            json.dump({"sha256": digest, "commit": commit}, handle)
    except OSError as error:
        log(f"не удалось сохранить состояние: {error}")


def push_snapshot(snapshot, message):
    """Собирает коммит в временном репозитории и перезаписывает ветку."""
    name, email = identity()
    url = remote_url()
    with tempfile.TemporaryDirectory(prefix="my_rpg_db_backup_") as workspace:
        repo = os.path.join(workspace, "repo")
        os.makedirs(os.path.join(repo, "backup"))
        shutil.copy2(snapshot, os.path.join(repo, "backup", "game.db"))
        run(["git", "init", "-q", "-b", BRANCH], cwd=repo)
        run(["git", "add", "-f", "backup/game.db"], cwd=repo)
        run(
            [
                "git",
                "-c", f"user.name={name}",
                "-c", f"user.email={email}",
                "commit", "-q", "-m", message,
            ],
            cwd=repo,
        )
        run(["git", "push", "-q", "--force", url, f"HEAD:refs/heads/{BRANCH}"], cwd=repo)
        commit = (run(["git", "rev-parse", "HEAD"], cwd=repo).stdout or "").strip()
    return commit


def main():
    log("--- старт ---")
    with tempfile.TemporaryDirectory(prefix="my_rpg_db_snap_") as workspace:
        snapshot = os.path.join(workspace, "game.db")
        try:
            size, digest = make_snapshot(snapshot)
        except Exception as error:
            log(f"ОШИБКА снимка: {error}")
            return 1
        log(f"снимок готов: {size} байт")

        if digest == previous_digest():
            log("база не изменилась, ветка не перезаписывается")
            return 0

        message = f"Снимок базы за {datetime.date.today():%d.%m.%Y}"
        try:
            commit = push_snapshot(snapshot, message)
        except Exception as error:
            log(f"ОШИБКА отправки: {error}")
            return 1
        save_state(digest, commit)
        log(f"ветка {BRANCH} обновлена одним коммитом {commit[:7]}")

    log("--- готово ---")
    return 0


if __name__ == "__main__":
    sys.exit(main())
