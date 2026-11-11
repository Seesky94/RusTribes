# -*- coding: utf-8 -*-
"""Здоровье свиперов: серия падений считается, успех сбрасывает, порог алерта."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from game.sweepers import (
    SWEEP_FAIL_ALERT, _SWEEP_HEALTH, note_sweep_fail, note_sweep_ok,
    sweeper_health,
)

NAME = "test_sweeper"


def reset():
    _SWEEP_HEALTH.pop(NAME, None)


# 1. Неизвестный свипер — нулевое здоровье, а не KeyError.
assert sweeper_health(NAME) == {"fails": 0, "last_ok": 0.0, "last_error": ""}

# 2. Падения считаются подряд и хранят последнюю ошибку.
reset()
note_sweep_fail(NAME, ValueError("boom"))
note_sweep_fail(NAME, RuntimeError("second"))
health = sweeper_health(NAME)
assert health["fails"] == 2, health
assert health["last_error"].startswith("RuntimeError"), health

# 3. Успех сбрасывает серию и ставит время работы.
note_sweep_ok(NAME)
health = sweeper_health(NAME)
assert health["fails"] == 0 and health["last_ok"] > 0 and health["last_error"] == "", health

# 4. Серия до порога алерта не летит в error (проверяем счётчик), порог — ровно 3.
reset()
for _ in range(SWEEP_FAIL_ALERT):
    note_sweep_fail(NAME, ValueError("x"))
assert sweeper_health(NAME)["fails"] == SWEEP_FAIL_ALERT

# 5. sweeper_health возвращает копию: чужое изменение не ломает реестр.
health["fails"] = 999
assert sweeper_health(NAME)["fails"] == SWEEP_FAIL_ALERT

print("Здоровье свиперов: OK")
