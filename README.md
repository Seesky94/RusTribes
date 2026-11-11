# Племена Руси

MMORTS-бот ВК на Python и SQLite. Игра ведётся только в личке бота; в беседах бот молчит.

## Запуск

Для локального запуска нужен Python из `requirements.lock` и файл `.env` (шаблон — `.env.example`):

```bash
python -m pip install -r requirements.lock
set VK_TOKEN=...
set VK_GROUP_ID=...
python main.py
```

На домашнем ПК бот живёт под сторожем: `scripts/watchdog.py`. Подробности расписания, окон и перезагрузок — `docs/UPTIME.md`.

## Перезапуск после правки

Python читает код один раз при старте. После правки:

```bash
python scripts/watchdog.py --restart-now
```

Затем проверьте в `logs/bot.log` строки «стартовая проверка» и «Бот запущен», а также что PID в `logs/bot.pid` сменился.

## Тесты

Полный набор:

```bash
python scripts/run_all_tests.py
```

Для быстрых проверок дозора и мёртвого кода:

```bash
python scripts/test_lint.py
python scripts/test_dead_code.py
```

## Восстановление

Полный снапшот проекта делается скриптом:

```bash
python scripts/backup_project.py
```

Он копирует код, базу и шаблон окружения, но не кладёт настоящий `.env` открытым текстом. Инструкция восстановления лежит в снапшоте рядом с копией: `RESTORE.txt`.

## Документация

- `docs/PROJECT_CONTEXT.md` — контекст для новой сессии и архитектура.
- `docs/ROADMAP.md` — этапы и статусы.
- `docs/CHANGELOG.md` — что меняли и зачем.
- `docs/UPTIME.md` — живой бот, сторож, задания и окна работы.
