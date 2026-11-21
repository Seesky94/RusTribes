# -*- coding: utf-8 -*-
"""Сторож бота: решения и действия на настоящих файлах, без живого бота.

Проверяем то, где ошибка стоит дорого:

1. Решение (`decide`) — сердце сторожа. Решать по одному PID значит не заметить
   зависшего бота (процесс жив, команд не слышно); решать по пульсу без PID —
   убивать того, кого нет.
2. Окно расписания считается по Москве, а не по часам машины, и его границы
   читаются как «начало входит, конец нет». За закрытым окном сторож гасит игру,
   а не поднимает её.
3. Перед убийством сторож спрашивает у системы командную строку: у игры в ней
   есть `main.py`. Номер процесса Windows отдаёт повторно, и без этой проверки
   сторож однажды прибил бы чужое.
4. Пути разведены: игра пишет в `logs/`, сторож и расписание — в `logs/ops/`,
   чтобы перезапуск одного не путал другого. Запуск идёт под `pythonw` — без окна.

Действия гоняем в `--dry-run`: тест не должен поднимать бота.
"""
import contextlib
import io
import os
import subprocess
import sys
import tempfile
import time
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

import watchdog as W  # noqa: E402


def check_decisions():
    # Бот не запущен: ни PID, ни пульса.
    assert W.decide(False, None, None) == "start"
    assert W.decide(False, 5, 5) == "start"
    # Бот жив и пульс свежий — трогать нечего.
    assert W.decide(True, 10, 10) == "ok"
    # ВК отвечает редко, но пульс свежий: бот жив, ждём сеть.
    assert W.decide(True, 30, 5000) == "offline"
    # Пульс протух — завис, даже если процесс жив.
    assert W.decide(True, 200, 100) == "restart"
    # Пульса нет вовсе при живом процессе — тот же вердикт.
    assert W.decide(True, None, 1) == "restart"
    # Границы читаются как «строго больше запаса».
    assert W.decide(True, 180, 1) == "ok"
    assert W.decide(True, 181, 1) == "restart"
    print("1. Решение сторожа: запуск / перезапуск / ждём сеть / ничего: OK")


def check_memory_and_stuck_notice():
    """Память — причина для перезапуска сама по себе; зависание вне окна видно.

    Машина у игры своя, та же, что у хозяина, поэтому съевший лимит процесс
    вреднее зависшего: зависший хоть тишина, а этот отнимает у человека его
    компьютер. Решение принимается сразу и без окна.
    """
    # Живой бот в нынешних 110 МБ при пульсе в 10 с — не трогать.
    assert W.decide(True, 10, 10, mem_mb=110) == "ok"
    # Порог пересечён при свежем пульсе — всё равно перезапуск.
    assert W.decide(True, 10, 10, mem_mb=W.MEM_LIMIT_MB + 1) == "restart"
    assert W.decide(True, 10, 10, mem_mb=W.MEM_LIMIT_MB) == "ok"
    # Не узнали память — не выдумываем причину.
    assert W.decide(True, 10, 10, mem_mb=None) == "ok"
    # Проверка выключена порогом 0.
    assert W.decide(True, 10, 10, mem_mb=99999, mem_limit=0) == "ok"
    # Мёртвый процесс остаётся «поднять»: память мёртвого не измеряется,
    # и никакой порог не должен превращать подъём в перезапуск.
    assert W.decide(False, None, None, mem_mb=None) == "start"
    # Без PID спросить нечего — и PowerShell звать незачем.
    assert W.process_memory_mb(None) is None
    assert W.process_memory_mb(0) is None
    assert W.parse_args(["--ensure"]).mem_limit == W.MEM_LIMIT_MB
    assert W.parse_args(["--ensure", "--mem-limit", "0"]).mem_limit == 0

    # Зависание вне окна видно, но руками не трогается: одна строка в полчаса
    # простоя, чтобы про него узнали, а не обнаружили утром.
    assert not W.stuck_notice_due(None)      # пульса нет — это «нет пульса»
    assert not W.stuck_notice_due(10)        # свежий пульс
    assert not W.stuck_notice_due(W.STALE_SEC)
    assert not W.stuck_notice_due(600)       # десять минут простоя — рано
    assert W.stuck_notice_due(W.STUCK_NOTICE_SEC + 1)
    assert W.stuck_notice_due(W.STUCK_NOTICE_SEC * 3 + 1)

    # И живая проверка: снаружи окна простоявший бот всё равно не трогают —
    # но про зависание пишут, иначе до утра это нигде не видно.
    with tempfile.TemporaryDirectory() as tmp:
        log = run_once(tmp, pid=os.getpid(),
                       heartbeat_age=W.STUCK_NOTICE_SEC + 60,
                       window=closed_window(), extra=["--ensure"],
                       pid_started_age=PID_LONG_AGE)
    assert "игра зависла" in log, log
    assert "сделал бы" not in log, log
    # Десяти минут простоя для такой строки мало — молчим.
    with tempfile.TemporaryDirectory() as tmp:
        log = run_once(tmp, pid=os.getpid(), heartbeat_age=600,
                       window=closed_window(), extra=["--ensure"],
                       pid_started_age=PID_LONG_AGE)
    assert "игра зависла" not in log, log
    print("21. Память решает сразу, зависание вне окна видно, но не трогается: OK")


def check_window():
    """Окно считается по Москве, а не по часам машины."""
    window = W.parse_window("08:00-17:00")
    assert window == (480, 1020), window
    # 05:00 UTC — это 08:00 МСК: окно только что открылось.
    assert W.in_window(now=5 * 3600, window=window)
    # 04:59 UTC — 07:59 МСК: ещё закрыто.
    assert not W.in_window(now=4 * 3600 + 59 * 60, window=window)
    # 14:00 UTC — ровно 17:00 МСК: закрылось (конец окна не входит).
    assert not W.in_window(now=14 * 3600, window=window)
    assert W.in_window(now=13 * 3600 + 59 * 60, window=window)
    # Окно через полночь (ночная смена): 22:00–06:00 МСК.
    night = W.parse_window("22:00-06:00")
    assert W.in_window(now=20 * 3600, window=night), "23:00 МСК — внутри"
    assert W.in_window(now=2 * 3600, window=night), "05:00 МСК — ещё внутри"
    assert not W.in_window(now=10 * 3600, window=night)
    # Без окна — круглосуточно.
    assert W.in_window(now=0, window=None)
    assert "круглосуточно" in W.window_state("", now=0)
    assert "МСК" in W.window_state("08:00-17:00", now=10 * 3600)
    assert W.parse_window(None) is None
    print("2. Окно: границы по МСК, окно через полночь, круглосуточно: OK")


def check_window_gates_watchdog():
    """Окно решает судьбу сторожа, а не игры: игру не гасят никогда.

    Игра должна работать круглосуточно — дома мы над ней работаем, ночью она
    нужна живой. Поэтому в решении о игре расписания нет вовсе, а окно решает, что
    делает `--ensure`: в окне он поднимает ещё и сторожа, вне окна — только игру.
    """
    import inspect
    assert "window" not in inspect.signature(W.decide).parameters, \
        "расписание не должно участвовать в решении о игре"
    with tempfile.TemporaryDirectory() as tmp:
        log = run_once(tmp, pid=None, window=closed_window(), extra=["--ensure"])
        assert "сделал бы: запуск" in log, log
        assert "поднял бы сторожа" not in log, "вне окна сторож не нужен"
    with tempfile.TemporaryDirectory() as tmp:
        log = run_once(tmp, pid=None, window=open_window(), extra=["--ensure"])
        assert "поднял бы сторожа" in log, log
    print("3. Окно ограничивает сторожа, а не игру: OK")


def check_outside_window_is_gentle():
    """Вне окна остаётся одно дело — поднять лежащую игру, и ничего сверх него.

    Дома работает только сам чат-бот, а вся обслуга стоит: если бы пятиминутное
    задание вне окна «чинило» игру по протухшему пульсу, наши правки и перезапуски
    шли бы в борьбе с ним — а под правками бот и сам выглядит притихшим. Поэтому
    живая игра вне окна неприкосновенна: ни перезапуска, ни починки «зависания»,
    сколько бы ни был стар пульс и сколько бы ни жил процесс.
    """
    live_pid = os.getpid()
    # Пульс протух, но игру подняли только что: это наш перезапуск после правок.
    with tempfile.TemporaryDirectory() as tmp:
        log = run_once(tmp, pid=live_pid, heartbeat_age=600, window=closed_window(),
                       extra=["--ensure"], pid_started_age=PID_FRESH_AGE)
    assert "сделал бы" not in log, log
    # Та же протухшая игра, но живёт давно: раньше её считали зависшей и чинили.
    # Теперь — нет: дома обслуги не бывает, хозяин рядом и разберётся сам.
    with tempfile.TemporaryDirectory() as tmp:
        log = run_once(tmp, pid=live_pid, heartbeat_age=600, window=closed_window(),
                       extra=["--ensure"], pid_started_age=PID_LONG_AGE)
    assert "сделал бы" not in log, log
    assert "висит" not in log, log
    # Пульс свежий — тоже не трогают: возраст файла тут ни при чём.
    with tempfile.TemporaryDirectory() as tmp:
        log = run_once(tmp, pid=live_pid, heartbeat_age=10, window=closed_window(),
                       extra=["--ensure"], pid_started_age=PID_LONG_AGE)
    assert "сделал бы" not in log, log
    # В окне та же протухшая игра чинится — там обслуга как раз и работает.
    with tempfile.TemporaryDirectory() as tmp:
        log = run_once(tmp, pid=live_pid, heartbeat_age=600, window=open_window(),
                       extra=["--ensure"], pid_started_age=PID_LONG_AGE)
    assert "сделал бы: перезапуск" in log, log
    # Совсем закрытое окно с лежащей игрой: поднять — можно, гасить — нечего.
    with tempfile.TemporaryDirectory() as tmp:
        log = run_once(tmp, pid=None, window=closed_window(), extra=["--ensure"])
    assert "вне окна: игра лежала — поднимаю" in log, log
    assert "поднял бы сторожа" not in log, log
    print("12. Вне окна: только поднять лежащую, живую не трогаем ничем: OK")


def check_newer_code():
    """Правка кода — повод перезапустить игру, и решает содержимое, а не время.

    Python читает файлы один раз, при старте: до перезапуска игра держит в памяти
    старый код. Сторож сравнивает слепок (sha1 модулей), который игра пишет на
    старте, с нынешним: `git checkout` и `touch` меняют время файла, но не его
    содержимое, и перезапускать из-за них игру незачем. Порог `code_settle` не
    даёт дёргать её посреди пачки правок, а тесты в `scripts/` игрой не считаются.
    """
    import runtime
    from game.janitor import LOG_KEEP_NAMES

    now = time.time()
    live_pid = os.getpid()

    # Решение — отдельно от файлов и процессов.
    assert W.decide(True, 10, 10, code_changed=["game/x.py"], code_age=300) == "restart"
    assert W.decide(True, 10, 10, code_changed=["game/x.py"], code_age=60) == "ok"
    assert W.decide(True, 10, 10, code_changed=["game/x.py"], code_age=60,
                    code_settle=0) == "restart"
    assert W.decide(True, 10, 10) == "ok"                      # не знаем — молчим
    assert W.decide(True, 10, 10, code_changed=[], code_age=300) == "ok"
    # Удалённый модуль времени не имеет — ждать его «улежания» нечего.
    assert W.decide(True, 10, 10, code_changed=["game/x.py"], code_age=None) == "restart"
    # Игра лежит — её поднимают, а не «перезапускают по коду».
    assert W.decide(False, None, None, code_changed=["game/x.py"]) == "start"
    # Память и пульс важнее кода: первыми и называются.
    assert W.decide(True, 10, 10, mem_mb=W.MEM_LIMIT_MB + 1,
                    code_changed=["game/x.py"], code_age=300) == "restart"

    def project(name):
        """Проект-пустышка: модули игры и свежий тест, который игру не старит."""
        root = Path(name)
        for sub in ("game", "screens", "scripts"):
            (root / sub).mkdir(parents=True)
        (root / "main.py").write_text("MAIN = 1\n", encoding="utf-8")
        (root / "game" / "battle.py").write_text("BATTLE = 1\n", encoding="utf-8")
        (root / "screens" / "research.py").write_text("RESEARCH = 1\n", encoding="utf-8")
        (root / "scripts" / "test_battle.py").write_text("TEST = 1\n", encoding="utf-8")
        os.utime(root / "main.py", (now - 700, now - 700))
        os.utime(root / "game" / "battle.py", (now - 650, now - 650))
        os.utime(root / "screens" / "research.py", (now - 600, now - 600))
        os.utime(root / "scripts" / "test_battle.py", (now, now))
        return root

    def project_with_stamp(tmp, edit_age=None, touch_only=False):
        """Проект, слепок старта и (если просили) правка после него."""
        root = project(Path(tmp) / "project")
        stamp = Path(tmp) / "bot.code"
        runtime.write_code_stamp(stamp, root=root)
        if touch_only:
            os.utime(root / "game" / "battle.py", None)   # время — сейчас, знаки те же
        elif edit_age is not None:
            battle = root / "game" / "battle.py"
            battle.write_text("BATTLE = 3\n", encoding="utf-8")
            stamp_time = time.time() - edit_age
            os.utime(battle, (stamp_time, stamp_time))
        return root, stamp

    with tempfile.TemporaryDirectory() as tmp:
        root = project(Path(tmp) / "project")
        stamp_path = Path(tmp) / "bot.code"
        # Слепок пишет игра на старте: в нём загруженные модули, и только они.
        runtime.write_code_stamp(stamp_path, root=root)
        stamp = runtime.read_code_stamp(stamp_path)
        assert "game/battle.py" in stamp, stamp
        assert "scripts/test_battle.py" not in stamp, stamp
        # Проект в точности тот, что загружен, — расхождений нет.
        assert W.code_since_start(root, stamp_path, game_age=3600, now=now) == ([], None)
        # `touch` меняет время, но не содержимое: перезапуска не будет.
        os.utime(root / "game" / "battle.py", (now, now))
        assert W.code_since_start(root, stamp_path, game_age=3600, now=now) == ([], None)
        # Правка содержимого видна, а возраст файла говорит, улежалась ли она.
        battle = root / "game" / "battle.py"
        battle.write_text("BATTLE = 2\n", encoding="utf-8")
        changed, age = W.code_since_start(root, stamp_path, game_age=3600, now=now)
        assert changed == ["game/battle.py"], changed
        assert age is not None and age < 60, age
        assert not W.code_ready(changed, age), "свежую правку перезапускать рано"
        os.utime(battle, (now - 600, now - 600))
        changed, age = W.code_since_start(root, stamp_path, game_age=3600, now=now)
        assert changed == ["game/battle.py"] and 590 < age < 620, (changed, age)
        assert W.code_ready(changed, age)
        # Содержимое вернули как было — расхождения нет, хоть время и свежее.
        battle.write_text("BATTLE = 1\n", encoding="utf-8")
        assert W.code_since_start(root, stamp_path, game_age=3600, now=time.time()) \
            == ([], None)
        # Новый и удалённый модуль — тоже расхождение, и свежий идёт первым.
        (root / "screens" / "science.py").write_text("SCIENCE = 1\n", encoding="utf-8")
        (root / "screens" / "research.py").unlink()
        changed, age = W.code_since_start(root, stamp_path, game_age=3600, now=now)
        assert set(changed) == {"screens/science.py", "screens/research.py"}, changed
        assert changed[0] == "screens/science.py", changed
        # Битый слепок читается как «слепка нет», а не роняет сторожа.
        stamp_path.write_text("не json", encoding="utf-8")
        assert runtime.read_code_stamp(stamp_path) is None

    # Без слепка (игра старше 20.10) работает прежнее правило по возрасту файла.
    with tempfile.TemporaryDirectory() as tmp:
        root = project(Path(tmp) / "project")
        missing = Path(tmp) / "none.code"
        changed, age = W.code_since_start(root, missing, game_age=3600, now=now)
        assert [Path(p).name for p in changed] == ["research.py"], changed
        assert W.code_since_start(root, missing, game_age=60, now=now) == ([], None)

    # Игра пишет слепок на старте, а уборщик его не трогает.
    assert "write_code_stamp()" in (ROOT / "main.py").read_text(encoding="utf-8"), \
        "игра не пишет слепок кода на старте"
    assert "bot.code" in LOG_KEEP_NAMES, LOG_KEEP_NAMES

    # В окне: правка улежалась — перезапуск, и причина называет модуль, а не пульс.
    with tempfile.TemporaryDirectory() as tmp:
        root, stamp = project_with_stamp(tmp, edit_age=600)
        log = run_once(tmp, pid=live_pid, heartbeat_age=10, vk_age=10,
                       window=open_window(), code_root=root, code_stamp=stamp,
                       pid_started_age=PID_LONG_AGE)
    assert "сделал бы: перезапуск" in log, log
    assert "код разошёлся с загруженным" in log and "game/battle.py" in log, log
    assert "зависла" not in log, log

    # Тот же файл только тронут: время свежее, содержимое то же — не трогаем игру.
    with tempfile.TemporaryDirectory() as tmp:
        root, stamp = project_with_stamp(tmp, touch_only=True)
        log = run_once(tmp, pid=live_pid, heartbeat_age=10, vk_age=10,
                       window=open_window(), code_root=root, code_stamp=stamp,
                       pid_started_age=PID_LONG_AGE)
    assert "сделал бы" not in log, log

    # Правка только что записана — ждём, пока улежится.
    with tempfile.TemporaryDirectory() as tmp:
        root, stamp = project_with_stamp(tmp, edit_age=20)
        log = run_once(tmp, pid=live_pid, heartbeat_age=10, vk_age=10,
                       window=open_window(), code_root=root, code_stamp=stamp,
                       pid_started_age=PID_LONG_AGE)
    assert "сделал бы" not in log, log

    # Дома (окно закрыто) — тоже перезапускает: иначе правку увидят только утром.
    with tempfile.TemporaryDirectory() as tmp:
        root, stamp = project_with_stamp(tmp, edit_age=600)
        log = run_once(tmp, pid=live_pid, heartbeat_age=10, vk_age=10,
                       window=closed_window(), extra=["--ensure"],
                       code_root=root, code_stamp=stamp,
                       pid_started_age=PID_LONG_AGE)
    assert "вне окна: код разошёлся с загруженным" in log, log
    assert "сделал бы: перезапуск" in log, log

    # Дома зависшую не трогают — даже если код разошёлся.
    with tempfile.TemporaryDirectory() as tmp:
        root, stamp = project_with_stamp(tmp, edit_age=600)
        log = run_once(tmp, pid=live_pid, heartbeat_age=600, vk_age=10,
                       window=closed_window(), extra=["--ensure"],
                       code_root=root, code_stamp=stamp,
                       pid_started_age=PID_LONG_AGE)
    assert "сделал бы" not in log, log

    # Придержка сильнее кода: идут работы — игру не трогаем.
    with tempfile.TemporaryDirectory() as tmp:
        root, stamp = project_with_stamp(tmp, edit_age=600)
        (Path(tmp) / "bot.hold").write_text("1", encoding="ascii")
        log = run_once(tmp, pid=live_pid, heartbeat_age=10, vk_age=10,
                       window=open_window(), code_root=root, code_stamp=stamp,
                       pid_started_age=PID_LONG_AGE)
    assert "сделал бы" not in log, log

    # Проверка выключается флагом — и тогда код игру не трогает.
    with tempfile.TemporaryDirectory() as tmp:
        root, stamp = project_with_stamp(tmp, edit_age=600)
        log = run_once(tmp, pid=live_pid, heartbeat_age=10, vk_age=10,
                       window=open_window(), code_root=root, code_stamp=stamp,
                       extra=["--no-code-check"], pid_started_age=PID_LONG_AGE)
    assert "сделал бы" not in log, log

    # След пуска не врёт про перезапуск: номер сменился — это перезапуск.
    assert W.game_state_note(False, 10, 10, True, True) == "не трогана"
    assert W.game_state_note(False, 10, 11, True, True) == "перезапущена"
    assert W.game_state_note(False, None, 11, False, True) == "поднята"
    assert W.game_state_note(False, 10, None, True, False) == "лежит"
    assert W.game_state_note(True, 10, 11, True, True) == "держит придержка"

    args = W.parse_args([])
    assert args.code_check is True and Path(args.code_root) == ROOT, args
    assert Path(args.code_stamp) == runtime.BOT_CODE_PATH, args.code_stamp
    assert args.code_settle == W.CODE_SETTLE_SEC, args.code_settle
    assert W.parse_args(["--no-code-check"]).code_check is False
    assert W.parse_args(["--code-settle", "0"]).code_settle == 0
    assert runtime.CODE_DIRS == ("game", "screens"), runtime.CODE_DIRS
    print("23. Код новее игры: перезапуск по содержимому, без суеты и ложных тревог: OK")


def check_task_installer():
    """Задания Windows: команда без окна, расписание и «выполнять без входа».

    Игра и сторож должны вставать после перезагрузки сами, без экрана входа, и
    под одним хозяином: под SYSTEM (нужен админ, пароля не надо) или под
    пользователем с сохранёнными учётными данными. Проверяем именно это, а не
    выполнение schtasks: ставить задания тест не вправе.

    Отдельно — что окно больше не мигает: команда задания запускает `pythonw`
    напрямую, без `cmd.exe`, `.bat` и `start`. Консольное окно `cmd.exe` живёт доли
    секунды, и именно оно появлялось на экране раз в пять минут.
    """
    import install_tasks as T
    action = T.task_action(T.TASK_TICK)
    assert "cmd" not in action.casefold(), action
    assert ".bat" not in action.casefold(), action
    assert action.startswith('"{}"'.format(W.pythonw())), action
    assert '"{}"'.format(T.QUIET_TASK) in action, action
    # У каждой работы свой ярлык: иначе видно только «задание пускалось», а не какое
    # именно — а это и нужно, когда страховка без входа молчит.
    assert len(set(T.TASK_TAGS.values())) == len(T.TASK_TAGS), T.TASK_TAGS
    for name, tag in T.TASK_TAGS.items():
        assert T.task_action(name).endswith(" " + tag), T.task_action(name)
    # Своим пользователем команда идёт без пути к библиотекам: они у него и так видны.
    own = T.create_args(T.TASK_TICK, logged_on=True)
    assert own[own.index("/tr") + 1] == action, own
    # Команда задания обязана влезть в лимит `schtasks` (261 знак) — и своим
    # пользователем, и чужой учётной записью, где к ней добавляется путь к библиотекам.
    for name in T.TASK_TAGS:
        for alien in (False, True):
            built = T.task_action(name, alien_user=alien)
            assert len(built) <= 261, (name, alien, len(built), built)
            assert "--libs" in built if alien else "--libs" not in built, built
    # При запуске системы — один раз; страховка падений — раз в пять минут.
    boot = T.create_args(T.TASK_BOOT, user="ДОМ\\хозяин", password="секрет")
    tick = T.create_args(T.TASK_TICK, user="ДОМ\\хозяин", password="секрет")
    assert boot[boot.index("/sc") + 1] == "onstart", boot
    assert tick[tick.index("/sc") + 1] == "minute", tick
    assert tick[tick.index("/mo") + 1] == str(T.TICK_EVERY_MIN), tick
    assert "/mo" not in boot, boot
    # От имени пользователя — с сохранённым паролем: задание живёт без входа в систему.
    assert boot[boot.index("/ru") + 1] == "ДОМ\\хозяин", boot
    assert boot[boot.index("/rp") + 1] == "секрет", boot
    # Учётные данные: либо SYSTEM (без пароля), либо пользователь с паролем.
    system_boot = T.create_args(T.TASK_BOOT, user=None)
    assert system_boot[system_boot.index("/tn") + 1] == T.TASK_BOOT, system_boot
    assert "--libs" in system_boot[system_boot.index("/tr") + 1], system_boot
    system = T.create_args(T.TASK_TICK, user=None)
    assert system[system.index("/ru") + 1] == "SYSTEM", system
    assert "/rp" not in system, "SYSTEM пароля не требует"
    assert "/f" in boot and "/tr" in boot, boot
    # Старое задание, ждавшее входа в систему, при установке снимается.
    assert "my_rpg_watchdog_tick" in T.OLD_TASKS, T.OLD_TASKS
    print("13. Задания Windows: команда без окна, расписание, «без входа»: OK")


def check_task_takeover():
    """Смена хозяина задания: чужое снимаем до своего, а не поверх него.

    Windows отдаёт задание только тому, кто его поставил: задание от SYSTEM обычной
    консолью не переписать (`/f` не помогает), и на машине остались бы два хозяина у
    одной игры. Чужая копия нам не видна (чужой процесс не открывается на чтение), но
    жива — и свою копию никто бы уже не поднял. Поэтому проверяем главное: сперва
    снять, потом поставить, — и что без снятия установка честно отказывается.
    """
    import install_tasks as T
    assert T.same_user("MSI\\kompek", "kompek"), "домен в сравнении не мешает"
    assert T.same_user("СИСТЕМА", "система"), "регистр не должен решать"
    assert T.same_user("kompek", "MSI\\kompek")
    assert not T.same_user("СИСТЕМА", "kompek"), "разные хозяева — не один и тот же"
    assert not T.same_user("", "kompek"), "пустое имя — не «то же самое»"
    # Хозяина читаем у системы, а не угадываем: у своего же процесса спросить можно.
    assert T.same_user(T.process_owner(os.getpid()), T.current_user()), \
        "у своего процесса хозяина спросить должно быть можно"
    assert T.process_owner(None) is None, "без номера процесса хозяина не спрашивают"

    calls = []
    owners = {T.TASK_BOOT: "СИСТЕМА", T.TASK_TICK: "СИСТЕМА"}

    def fake_info(name):
        owner = owners.get(name)
        if not owner:
            return None
        return {"state": "Ready", "user": owner, "last": "?", "result": "0", "next": "?"}

    def fake_tool(args, fail=False):
        """Как Windows: задание принадлежит тому, для кого его создали."""
        calls.append(list(args))
        if fail:
            return 1, "", "Отказано в доступе"
        if args[:2] == ["schtasks", "/create"]:
            # Задания без учётных данных («при входе») идут без `/ru`: хозяин у них —
            # тот, кто вошёл в систему.
            owner = args[args.index("/ru") + 1] if "/ru" in args else T.current_user()
            owners[args[args.index("/tn") + 1]] = owner
        elif args[:2] == ["schtasks", "/delete"]:
            owners.pop(args[args.index("/tn") + 1], None)
        return 0, "", ""

    saved = (T.run_tool, T.task_info, T.print_status, T.is_elevated)
    T.run_tool = fake_tool
    T.task_info = fake_info
    T.print_status = lambda: None
    # Установка идёт из консоли администратора: без прав задание «при запуске системы»
    # не поставить. Сами права у системы тест не спрашивает.
    T.is_elevated = lambda: True
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            code = T.install(T.parse_args(["--install", "--user", "MSI\\kompek",
                                           "--password", "секрет"]))
        assert code == 0, "переезд на свою учётку должен сложиться"
        def named(call, verb, name):
            """Это вызов schtasks с нужным глаголом и про нужное задание?"""
            return call[:2] == ["schtasks", verb] and call[call.index("/tn") + 1] == name

        first_create = next(i for i, call in enumerate(calls)
                            if named(call, "/create", T.TASK_BOOT))
        for name in (T.TASK_BOOT, T.TASK_TICK):
            assert any(named(call, "/delete", name) for call in calls[:first_create]), \
                "чужое задание {} надо снять раньше, чем ставить своё".format(name)
        creates = [call for call in calls if call[:2] == ["schtasks", "/create"]]
        assert len(creates) == 3, creates
        for call in creates:
            name = call[call.index("/tn") + 1]
            if name == T.TASK_LOGON:
                # «При входе» — без учётных данных: оно и работает только пока
                # пользователь вошёл, поэтому пароль ему не нужен вовсе.
                assert "/rp" not in call and "/ru" not in call, call
                assert call[call.index("/sc") + 1] == "onlogon", call
                continue
            assert call[call.index("/ru") + 1] == "MSI\\kompek", call
            assert call[call.index("/rp") + 1] == "секрет", call
        assert owners[T.TASK_BOOT] == "MSI\\kompek", owners
        # Снять чужое не вышло (нет прав) — своё не ставим: два хозяина хуже, чем один
        # чужой, потому что оба считают свою копию игры единственной.
        calls = []
        owners[T.TASK_BOOT] = owners[T.TASK_TICK] = "СИСТЕМА"
        T.run_tool = lambda args: fake_tool(args, fail=True)
        with contextlib.redirect_stdout(io.StringIO()):
            code = T.install(T.parse_args(["--install", "--user", "MSI\\kompek",
                                           "--password", "секрет"]))
        assert code == 2, "без снятия чужого задания переезд невозможен"
        assert not [call for call in calls if call[:2] == ["schtasks", "/create"]], calls
        # Без прав администратора задание «при запуске системы» не поставить — и лучше
        # сказать это сразу, чем оставить половинчатую установку: страховка есть, а
        # после перезагрузки до входа игру поднимать некому.
        calls = []
        T.run_tool = fake_tool
        T.is_elevated = lambda: False
        with contextlib.redirect_stdout(io.StringIO()):
            code = T.install(T.parse_args(["--install", "--user", "MSI\\kompek",
                                           "--password", "секрет"]))
        assert code == 2, "без прав установка должна останавливаться"
        assert not calls, "без прав ничего не трогаем"
    finally:
        T.run_tool, T.task_info, T.print_status, T.is_elevated = saved
    print("19. Смена хозяина задания: сперва снять чужое, потом своё: OK")


def check_power_parser():
    """Спящий компьютер = упавший бот, поэтому состояние питания читаем обратно.

    В выводе `powercfg /q` рядом с текущим значением лежат границы диапазона и
    «инкремент возможных настроек» — все три тоже с `0x`. Инкремент идёт первым, и без
    его отбрасывания «никогда» (0) читалось как «1»: отчёт уверял, что компьютер
    уснёт, когда тот спать не собирался, — а выглядит это как «кто-то включил сон».
    Строки для старой сборки могут быть на английском — парсер знает оба языка.
    """
    import install_autostart as I
    russian = (
        "    GUID параметра настройки: 29f6c1db (Сон после)\n"
        "      Минимально возможное значение: 0x00000000\n"
        "      Максимально возможное значение: 0xffffffff\n"
        "      Инкремент возможных настроек: 0x00000001\n"
        "      Текущий индекс настройки питания от сети: 0x00000000\n"
        "      Текущий индекс настройки питания от батарей: 0x00000000\n")
    assert I.parse_power_values(russian) == ("0x00000000", "0x00000000"), \
        I.parse_power_values(russian)
    english = (
        "  Minimum Possible Setting: 0x00000000\n"
        "  Maximum Possible Setting: 0xffffffff\n"
        "  Increment Possible Setting: 0x00000001\n"
        "  Current AC Power Setting Index: 0x00000258\n"
        "  Current DC Power Setting Index: 0x00000000\n")
    assert I.parse_power_values(english) == ("0x00000258", "0x00000000")
    assert I.parse_power_values("ничего похожего") is None
    # «Никогда» обязательно для всего, что мы вообще читаем: и сна с гибернацией, и
    # диска, и гашения монитора. Тёмный экран — то, из-за чего работающий компьютер
    # принимают за уснувший, а бот страдает именно от настоящего сна.
    watched = {alias: must for alias, _, _, must in I.WATCHED_POWER_SETTINGS}
    assert watched["STANDBYIDLE"] and watched["HIBERNATEIDLE"], watched
    assert watched["DISKIDLE"] and watched[I.MONITOR_ALIAS], watched
    # Псевдоним монитора в `powercfg` — VIDEOIDLE: с чужим именем настройка не
    # читалась, и отчёт молчал ровно про тёмный экран.
    settings = {name for name, _, _ in I.SLEEP_OFF_SETTINGS}
    for alias in ("standby-timeout", "hibernate-timeout", "disk-timeout",
                  "monitor-timeout"):
        assert alias + "-ac" in settings and alias + "-dc" in settings, settings
    print("14. Питание: сон, гибернация, диск и экран — «никогда» и AC/DC: OK")


def check_task_trace():
    """След пусков заданий: молчание сторожа не должно выглядеть поломкой.

    Тихий пуск (чинить было нечего) и неслучившееся задание дают одно и то же — ни
    строчки в логах. Поэтому каждый пуск оставляет короткую строку в своём файле,
    и по нему видно и то, что задание сработало, и то, что оно сделало.
    """
    import runtime
    with tempfile.TemporaryDirectory() as tmp:
        trace = Path(tmp) / "task_runs.log"
        W.trace_line("задание: вне окна · игра не трогана · сторож не нужен",
                     path=trace, now=1_700_000_000)
        W.trace_line("задание: в окне · игра поднята · сторож поднят",
                     path=trace, now=1_700_000_060)
        lines = trace.read_text(encoding="utf-8").splitlines()
        assert len(lines) == 2, lines
        assert "вне окна" in lines[0] and "сторож поднят" in lines[1], lines
        # Старый след уезжает в .1.log — файл не растёт бесконечно.
        trace.write_text("x" * (W.TRACE_MAX_BYTES + 1), encoding="ascii")
        W.trace_line("задание: после ротации", path=trace)
        assert trace.with_suffix(".1.log").exists(), "ротация следа не сработала"
        assert "после ротации" in trace.read_text(encoding="utf-8")
    assert str(runtime.TASK_TRACE_PATH).replace("\\", "/").startswith("logs/ops/")
    print("15. След пусков заданий: пишется, ротируется, лежит в logs/ops: OK")


def check_process_identity():
    """Перед убийством сторож убеждается, что перед ним именно игра."""
    assert W.is_game_bot(os.getpid()) is False, "тест не должен считаться игрой"
    assert W.is_game_bot(None) is None, "номера нет — и проверять нечего"
    print("4. Чужой процесс по номеру сторож не тронет: OK")


def check_paths_and_pythonw():
    """Игра и сторож пишут в разные места, а запуск идёт без консоли."""
    import runtime
    assert str(runtime.BOT_PID_PATH).replace("\\", "/").startswith("logs/")
    assert str(runtime.WATCHDOG_PID_PATH).replace("\\", "/").startswith("logs/ops/")
    assert runtime.WATCHDOG_PID_PATH.name != runtime.BOT_PID_PATH.name
    assert str(runtime.BOT_STOP_FLAG).replace("\\", "/").startswith("logs/ops/")
    assert str(runtime.BOT_HOLD_FLAG).replace("\\", "/").startswith("logs/ops/")
    quiet = W.pythonw()
    assert quiet.endswith("pythonw.exe") or quiet == sys.executable, quiet
    print("5. Пути разведены (logs/ и logs/ops/), запуск без консоли: OK")


def check_hot_cycle():
    """Тормоз частых падений: три попытки за десять минут — и стоп."""
    now = 10_000.0
    recent, stop = W.hot_cycle_stop([now - 60, now - 120], now)
    assert not stop and len(recent) == 2, (recent, stop)
    recent, stop = W.hot_cycle_stop([now - 60, now - 120, now - 240], now)
    assert stop, "третья попытка за окно — уже стоп"
    # Старые попытки из окна выпадают: утренние падения вечером не мешают.
    recent, stop = W.hot_cycle_stop([now - 3600, now - 4000, now - 5000], now)
    assert not stop and recent == [], recent
    print("6. Тормоз частых падений: три попытки за 10 минут — пауза: OK")


def check_pulse_io():
    with tempfile.TemporaryDirectory() as tmp:
        pulse = Path(tmp) / "bot.heartbeat"
        assert W.pulse_age(pulse) is None, "нет файла — нет и возраста"
        W.write_pulse(pulse, now=1000)
        assert W.pulse_age(pulse, now=1030) == 30
        pulse.write_text("мусор", encoding="utf-8")
        assert W.pulse_age(pulse) is None, "битый файл — как отсутствующий"
    print("7. Пульс: возраст считается, битый файл не пугает: OK")


def open_window() -> str:
    """Окно, которое заведомо открыто прямо сейчас: с прошлой минуты и на час вперёд.

    Считается по Москве и не зависит от того, когда тест запустили, — в отличие от
    «00:00-23:59», которое ровно в 23:59 перестаёт быть открытым.
    """
    local = time.gmtime(time.time() + W.MSK_OFFSET_HOURS * 3600)
    minute = (local.tm_hour * 60 + local.tm_min - 1) % W.MINUTES_IN_DAY
    left = "{}:{}".format(minute // 60, str(minute % 60).zfill(2))
    right_minute = (minute + 60) % W.MINUTES_IN_DAY
    right = "{}:{}".format(right_minute // 60, str(right_minute % 60).zfill(2))
    return "{}-{}".format(left, right)


def closed_window() -> str:
    """Окно, которое заведомо закрыто прямо сейчас: час спустя и на минуту."""
    local = time.gmtime(time.time() + W.MSK_OFFSET_HOURS * 3600)
    minute = local.tm_hour * 60 + local.tm_min + 60
    minute %= W.MINUTES_IN_DAY
    left = "{}:{}".format(minute // 60, str(minute % 60).zfill(2))
    right_minute = (minute + 1) % W.MINUTES_IN_DAY
    right = "{}:{}".format(right_minute // 60, str(right_minute % 60).zfill(2))
    return "{}-{}".format(left, right)


# Сколько игре «лет» по pid-файлу в каждом случае: наш перезапуск ставит свежий
# файл, а зависшая с ночи игра — старый.
PID_FRESH_AGE = 5
PID_LONG_AGE = 3600


def run_once(tmp, pid=None, heartbeat_age=None, vk_age=None, window=None, extra=(),
             pid_started_age=None, code_root=None, code_settle=None, code_stamp=None):
    """Один сухой прогон сторожа на временных файлах; возвращает его лог.

    `window` по умолчанию не задан — это «круглосуточно»: случаи про решения не
    должны зависеть от того, когда именно тест запустили.

    `pid_started_age` состаривает pid-файл: возраст файла — это возраст игры, и по
    нему бережный режим вне окна отличает наш свежий перезапуск от давней беды.

    `code_root` и `code_stamp` по умолчанию пусты: правок и слепка нет, и проверка
    кода не мешает случаям, которые к ней не относятся (иначе свежий файл самого
    проекта или его слепок решали бы за тест).
    """
    tmp = Path(tmp)
    code_root = Path(code_root) if code_root is not None else tmp / "project"
    code_stamp = Path(code_stamp) if code_stamp is not None else tmp / "bot.code"
    pid_file = tmp / "bot.pid"
    heartbeat = tmp / "bot.heartbeat"
    vk_pulse = tmp / "bot.vk"
    now = time.time()
    if pid is not None:
        pid_file.write_text(str(pid), encoding="ascii")
        if pid_started_age is not None:
            os.utime(pid_file, (now - pid_started_age, now - pid_started_age))
    if heartbeat_age is not None:
        W.write_pulse(heartbeat, now=now - heartbeat_age)
    if vk_age is not None:
        W.write_pulse(vk_pulse, now=now - vk_age)
    log = tmp / "watchdog.log"
    command = [sys.executable, str(ROOT / "scripts" / "watchdog.py"), "--once",
               "--dry-run",
               "--pid-file", str(pid_file),
               "--heartbeat", str(heartbeat), "--vk-pulse", str(vk_pulse),
               "--stop-flag", str(tmp / "bot.stop"),
               "--hold-flag", str(tmp / "bot.hold"),
               "--home-flag", str(tmp / "bot.home"),
               "--own-pid", str(tmp / "watchdog.pid"),
               "--own-heartbeat", str(tmp / "watchdog.heartbeat"),
               "--code-root", str(code_root), "--code-stamp", str(code_stamp),
               "--log", str(log)]
    if code_settle is not None:
        command += ["--code-settle", str(code_settle)]
    if window:
        command += ["--window", window]
    else:
        command += ["--no-window"]
    command += list(extra)
    result = subprocess.run(command, capture_output=True, text=True, cwd=str(ROOT))
    assert result.returncode == 0, result.stderr
    # Разовый проход молчит, когда делать нечего, — лога может и не быть.
    return log.read_text(encoding="utf-8") if log.exists() else ""


def check_actions():
    live_pid = os.getpid()  # этот тест — сам по себе живой процесс
    # Каждый случай — свой каталог: лог сторожа дописывается, и в общем файле
    # строка предыдущего прогона выдала бы чужое решение за своё.
    with tempfile.TemporaryDirectory() as tmp:
        assert "сделал бы: запуск" in run_once(tmp, pid=None)
    with tempfile.TemporaryDirectory() as tmp:
        assert "сделал бы" not in run_once(tmp, pid=live_pid, heartbeat_age=10, vk_age=10)
    with tempfile.TemporaryDirectory() as tmp:
        assert "сделал бы: перезапуск" in run_once(tmp, pid=live_pid, heartbeat_age=600)
    with tempfile.TemporaryDirectory() as tmp:
        log = run_once(tmp, pid=live_pid, heartbeat_age=1, vk_age=4000)
        assert "жду сеть" in log and "сделал бы" not in log, log
    # Идут работы: игру не трогают, даже если она лежит.
    with tempfile.TemporaryDirectory() as tmp:
        (Path(tmp) / "bot.hold").write_text("1", encoding="ascii")
        log = run_once(tmp, pid=None)
        assert "идут работы" in log and "сделал бы" not in log, log
    print("8. Действия: запуск / перезапуск / сеть / покой / работы: OK")


def check_second_watchdog():
    """Живой сторож уже есть — разовый проход не вмешивается."""
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        (tmp / "watchdog.pid").write_text(str(os.getpid()), encoding="ascii")
        W.write_pulse(tmp / "watchdog.heartbeat")   # живой сторож стучит пульсом
        log = run_once(tmp, pid=None)
        assert "сторож уже работает" in log, log
        assert "сделал бы" not in log, log
    print("9. Второй сторож не лезет в дела первого: OK")


def check_dead_watchdog_taken_over():
    """Файл с PID есть, а пульса нет — это не сторож, а чужой процесс с тем же
    номером: разовый проход обязан заступить, иначе страховка молчит вечно."""
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        (tmp / "watchdog.pid").write_text(str(os.getpid()), encoding="ascii")
        log = run_once(tmp, pid=None)
        assert "сторож уже работает" not in log, log
        assert "сделал бы: запуск" in log, log
    assert W.watchdog_alive(Path(tmp) / "watchdog.pid",
                            Path(tmp) / "watchdog.heartbeat") is None
    print("10. Мёртвый сторож не блокирует заступника: OK")


def check_autologon():
    """Автовход: без прав ничего не трогаем, а пароль снимаем двумя флагами.

    С пустым паролем и автовходом бот встаёт после перезагрузки сам — это последняя
    дыра простоя. Трогать систему тест не вправе, поэтому проверяем ровно то, где
    ошибиться дорого: отказ без прав и оба флага снятия пароля (одной пустой строки
    мало — «Требуется пароль» остаётся `Yes`, и поле пароля на экране входа тоже).
    """
    import install_autologon as A
    assert A.WINLOGON == r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Winlogon", \
        A.WINLOGON
    original_tool, original_elevated = A.run_tool, A.is_elevated
    original_clear, original_write = A.clear_password, A.write_winlogon
    calls, changed = [], []
    try:
        # Пароль снимаем двумя доводами сразу: пустая строка пароля и «пароль не
        # требуется». Только второе делает экран входа безусловным.
        A.run_tool = lambda cmd: (calls.append(list(cmd)), (0, "Команда выполнена", ""))[1]
        with contextlib.redirect_stdout(io.StringIO()):
            assert A.clear_password("проба") is True, "снятие пароля не прошло"
        assert calls and calls[0][:3] == ["net", "user", "проба"], calls
        assert "" in calls[0] and "/passwordreq:no" in calls[0], calls
        # Без прав — отказ и ни одного изменения: половинчатая настройка хуже всего,
        # потому что снаружи выглядит сделанной.
        A.is_elevated = lambda: False
        A.clear_password = lambda user: (changed.append(user), True)[1]
        A.write_winlogon = lambda values: changed.append(values)
        with contextlib.redirect_stdout(io.StringIO()):
            assert A.install(A.parse_args(["--install", "--blank-password"])) == 2, \
                "без прав установка должна отказывать"
        assert changed == [], changed
        # С правами и пустым паролем: автовход включён, пароль в реестре пуст нарочно —
        # разные описания автовхода требуют разного, а лишнее пустое значение безвредно.
        A.is_elevated = lambda: True
        skipped = []
        A.status = lambda args: (skipped.append(True), 0)[1]
        with contextlib.redirect_stdout(io.StringIO()):
            assert A.install(A.parse_args(["--install", "--blank-password"])) == 0
        written = [v for v in changed if isinstance(v, dict)]
        assert written, changed
        assert written[0]["AutoAdminLogon"] == "1", written[0]
        assert written[0]["DefaultPassword"] == "", written[0]
        assert written[0]["DefaultUserName"], written[0]
    finally:
        A.run_tool, A.is_elevated = original_tool, original_elevated
        A.clear_password, A.write_winlogon = original_clear, original_write
    print("20. Автовход: отказ без прав, пароль снят двумя флагами: OK")


def check_supervisor_writes_pid():
    """Долгий сторож записывает свой PID — иначе страховка поднимет второго.

    Этот баг ни один тест не ловил, потому что везде файл с номером писали руками.
    А в живом сторожа записи не было вовсе: `watchdog_alive` никого не находил, и в
    окне поднимался второй сторож — вдвоём они бы вдвоём же гасили и поднимали игру.
    """
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        own_pid = tmp / "watchdog.pid"
        own_heartbeat = tmp / "watchdog.heartbeat"
        hold = tmp / "bot.hold"
        hold.write_text("1", encoding="ascii")   # игру не трогать: тест не про игру
        command = [sys.executable, str(ROOT / "scripts" / "watchdog.py"),
                   "--interval", "0.2", "--window", "00:00-23:59",
                   "--own-pid", str(own_pid), "--own-heartbeat", str(own_heartbeat),
                   "--pid-file", str(tmp / "bot.pid"),
                   "--heartbeat", str(tmp / "bot.heartbeat"),
                   "--vk-pulse", str(tmp / "bot.vk"),
                   # Флаг «хозяин дома» — тоже свой: боевой `logs/ops/bot.home`
                   # на живой машине сторож немедленно убирает свой PID и
                   # выходит, и проверка ловила это гонкой (то проходит, то
                   # нет). Здесь пути сторожа изолированы все.
                   "--home-flag", str(tmp / "bot.home"),
                   "--stop-flag", str(tmp / "bot.stop"),
                   "--hold-flag", str(hold), "--log", str(tmp / "watchdog.log")]
        # Вывод сторожа — в файл, а не в DEVNULL: если он выйдет, не записав PID,
        # в отчёте будет видно почему, а не одно «не записал».
        child_out = tmp / "watchdog.child.log"
        with child_out.open("wb") as out:
            process = subprocess.Popen(command, cwd=str(ROOT),
                                       stdout=out, stderr=subprocess.STDOUT)
            try:
                # Ждём до минуты и смотрим на процесс: под параллельной
                # нагрузкой (четыре теста сразу) свежий интерпретатор со всем
                # проектом поднимается заметно дольше, а пятнадцати секунд
                # хватало не всегда — проверка флакала. Если сторож вышел сам,
                # ждать нечего: это настоящая поломка, и её видно сразу.
                deadline = time.time() + 60
                while time.time() < deadline:
                    if own_pid.exists() or process.poll() is not None:
                        break
                    time.sleep(0.1)
                assert process.poll() is None, \
                    "долгий сторож вышел, не записав PID (код {}):\n{}".format(
                        process.returncode,
                        child_out.read_text(encoding="utf-8", errors="replace")[-2000:])
                assert own_pid.exists(), "долгий сторож не записал свой PID за 60 с"
                assert int(own_pid.read_text(encoding="ascii")) == process.pid, own_pid
                W.write_pulse(own_heartbeat)
                assert W.watchdog_alive(own_pid, own_heartbeat) == process.pid, \
                    "страховка не видит живого сторожа"
            finally:
                process.terminate()
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=10)
    print("18. Долгий сторож записывает свой PID (второго не поднимут): OK")


def check_guard_files():
    """Лаунчер автозагрузки — только ASCII: cmd.exe читает .bat в OEM-кодировке."""
    import install_autostart as I
    text = I.launcher_text()
    text.encode("ascii")  # бросит UnicodeEncodeError, если завели кириллицу
    assert "scripts\\watchdog.py" in text and str(ROOT) in text, text
    assert "--window" in text, "в автозагрузке должно быть расписание"
    assert I.startup_path().name == I.STARTUP_FILE_NAME
    print("11. Лаунчер автозагрузки: ASCII, путь, сторож и расписание: OK")


def check_pid_of_another_user():
    """Чужой процесс («Отказано в доступе») — это «жив», а не «мёртв».

    На этом 16.09 вышло два бота сразу: игру подняло задание от SYSTEM, а наш
    перезапуск не смог открыть её процесс, счёл игру мёртвой и поднял вторую копию.
    Две копии вместе читают одни и те же события ВК — это хуже, чем пропущенный
    перезапуск, поэтому «не проверить» считается как «скорее жив».
    """
    import watchdog as W
    original = W._open_process
    try:
        W._open_process = lambda pid: (0, 5)          # процесс есть, но чужой
        assert W.pid_alive(1234) is True
        W._open_process = lambda pid: (0, 87)         # процесса нет такого
        assert W.pid_alive(1234) is False
        W._open_process = lambda pid: (777, 0)        # свой, открылся
        assert W.pid_alive(1234) is True
    finally:
        W._open_process = original
    assert W.pid_alive(None) is False
    # В самой игре та же проверка: иначе вторую копию не удержал бы и замок.
    import main
    source = Path(main.__file__).read_text(encoding="utf-8")
    assert "ERROR_ACCESS_DENIED = 5" in source and \
        "GetLastError() == ERROR_ACCESS_DENIED" in source, "замок игры про отказ в доступе не знает"
    print("16. Чужой процесс (отказ в доступе) — жив: дубль не поднимется: OK")


def check_task_launcher():
    """Безоконный пуск задания: работы, доводы и журнал — в коде, а не в обёртке.

    Обёртка `.bat` умела три вещи, и все три обязаны остаться: перейти в корень
    проекта, дать интерпретатору библиотеки проекта (без них задание от чужой
    учётной записи падает на первом импорте и молча возвращает 1) и записать свой
    вывод в `logs/ops/task_out.log` — у `pythonw` нет консоли, и без журнала причину
    отказа не увидеть вообще.
    """
    import install_tasks as T
    import quiet_task as Q
    # Работы в пуске и в установщике — один список: разойтись они не вправе, иначе
    # задание зовёт ярлык, которого пуск не знает, и молча ничего не делает.
    assert set(Q.JOBS) == set(T.TASK_TAGS.values()), (sorted(Q.JOBS), T.TASK_TAGS)
    assert Q.WINDOW == T.DEFAULT_WINDOW, (Q.WINDOW, T.DEFAULT_WINDOW)
    for job, args in Q.JOBS.items():
        assert "--ensure" in args and "--trace" in args, (job, args)
        assert args[args.index("--window") + 1] == Q.WINDOW, (job, args)
        assert args[args.index("--trace-tag") + 1] == job, (job, args)
    # Неизвестная работа — без доводов, а не с чужими: пусть лучше промолчит, чем
    # отрапортует «сделано» и не сделает.
    assert Q.job_args("нет-такой-работы") == [], Q.job_args("нет-такой-работы")
    # Корень проекта и журнал: свой файл рядом с остальными следами сторожа.
    assert Q.ROOT == ROOT and Q.WATCHDOG == ROOT / "scripts" / "watchdog.py", Q.ROOT
    assert Q.LOG_PATH.name == "task_out.log", Q.LOG_PATH
    assert Q.LOG_PATH.parent.name == "ops" and Q.LOG_PATH.parent.parent.name == "logs", \
        Q.LOG_PATH
    # Библиотеки проекта: поиск обязан отвечать не пустотой — иначе чужое задание
    # упадёт на первом же импорте, и снова молча. Здесь — площадка того же пользователя.
    libs = Q.project_libs()
    assert libs and all(p.is_dir() for p in libs), libs
    alien = T.task_action(T.TASK_TICK, alien_user=True)
    assert str(libs[-1]) in alien, (libs, alien)
    # Что именно просит у сторожа каждая работа — видно, не запуская сторожа.
    for job in Q.JOBS:
        done = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "quiet_task.py"), "--print-action", job],
            capture_output=True, text=True, encoding="utf-8", errors="replace")
        assert done.returncode == 0, (job, done.stdout, done.stderr)
        assert job in done.stdout and "--ensure" in done.stdout, done.stdout
    print("17. Безоконный пуск задания: работы, доводы, журнал: OK")


def check_home_mode():
    """«Хозяин дома» сильнее часов: окно открыто, а обслуживание молчит.

    Окно по расписанию — это «хозяин на работе». Но он возвращается с работы и уходит
    пораньше, и в обоих случаях в рабочие часы ему сторож не нужен, а время о том
    не знает: в два часа дня он уже дома. Поэтому флаг «хозяин дома» отключает всю
    обслугу независимо от часов — как вне окна: живую игру не трогают, лежащую
    поднимают. И переключение обязано быть мгновенным: иначе сторож, стоящий с утра,
    продолжал бы работать до следующего пуска задания, а задание — поднимать нового.
    """
    live_pid = os.getpid()
    # Окно открыто, а протухшая (или просто живая) игра не трогается и сторож не нужен.
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        (tmp / "bot.home").write_text("1", encoding="ascii")
        log = run_once(tmp, pid=live_pid, heartbeat_age=600, window=open_window(),
                       extra=["--ensure"], pid_started_age=PID_LONG_AGE)
    assert "сделал бы" not in log, log
    assert "поднял бы сторожа" not in log, log
    # Лежащая игра при «хозяин дома» поднимается — как вне окна.
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        (tmp / "bot.home").write_text("1", encoding="ascii")
        log = run_once(tmp, pid=None, window=open_window(), extra=["--ensure"])
    assert "поднимаю" in log and "сделал бы: запуск" in log, log

    # Одной командой: флаг встал и состояние приведено сразу — лишнего сторожа
    # сняли, живую игру не тронули.
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        log = run_once(tmp, pid=live_pid, heartbeat_age=600, window=open_window(),
                       extra=["--home", "--ensure"], pid_started_age=PID_LONG_AGE)
        assert "хозяин дома" in log, log
        assert (tmp / "bot.home").exists(), "флаг «хозяин дома» не встал"
        assert "сделал бы" not in log, log

    # Обратно: флаг снят, и в окне сторож снова нужен.
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        (tmp / "bot.home").write_text("1", encoding="ascii")
        log = run_once(tmp, pid=live_pid, heartbeat_age=600, window=open_window(),
                       extra=["--work", "--ensure"], pid_started_age=PID_LONG_AGE)
        assert "хозяин за работой" in log, log
        assert not (tmp / "bot.home").exists(), "флаг «хозяин дома» не снят"
        assert "поднял бы сторожа" in log, log

    # Придержка — тоже про «не трогать»: задание не должно поднимать сторожа,
    # которого всё равно нечем слушаться.
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        (tmp / "bot.hold").write_text("1", encoding="ascii")
        log = run_once(tmp, pid=None, window=open_window(), extra=["--ensure"])
    assert "поднял бы сторожа" not in log, log

    args = W.parse_args(["--home"])
    assert args.home is True and args.work is False, args
    assert W.parse_args(["--work"]).work is True
    assert W.parse_args([]).home is False and W.parse_args([]).work is False
    assert Path(args.home_flag).name == "bot.home", args.home_flag
    print("22. Хозяин дома: обслуживание молчит и в окне, придержка сторожа не ждёт: OK")


def check_child_windows_hidden():
    """Дочерние утилиты не открывают консоль на экране хозяина.

    Сторож живёт под `pythonw` — своего окна у него нет. Но `powershell` и
    `taskkill` — консольные приложения: без `CREATE_NO_WINDOW` каждое обращение
    к WMI (память игры спрашивается каждый цикл, раз в 20 с) поднимало окно.
    """
    if os.name != "nt":
        print("24. Дочерние окна: не Windows — проверять нечего: OK")
        return

    calls = []

    class Result:
        stdout = b""

    def fake_run(command, **kwargs):
        calls.append((list(command), kwargs))
        return Result()

    real_run = W.subprocess.run
    real_is_game, real_pid_alive = W.is_game_bot, W.pid_alive
    W.subprocess.run = fake_run
    try:
        W.process_command_line(os.getpid())
        W.process_owner(os.getpid())
        W.process_memory_mb(os.getpid())
        # taskkill идёт после проверки, что это игра; проверку подменяем, чтобы
        # не гасить настоящий процесс.
        W.is_game_bot = lambda pid: True
        W.pid_alive = lambda pid: False
        assert W.kill_bot(12345, lambda *_: None)
    finally:
        W.subprocess.run = real_run
        W.is_game_bot = real_is_game
        W.pid_alive = real_pid_alive

    assert len(calls) == 4, calls
    assert [command[0] for command, _ in calls] == [
        "powershell", "powershell", "powershell", "taskkill"], calls
    for command, kwargs in calls:
        assert kwargs.get("creationflags", 0) & W.CREATE_NO_WINDOW, (command, kwargs)

    # И запуск игры/сторожа: если `pythonw` вдруг нет, `python.exe` тоже не
    # должен показывать окно.
    launches = []

    class FakeProc:
        pid = 4242

    def fake_popen(command, **kwargs):
        launches.append(kwargs)
        return FakeProc()

    real_popen = W.subprocess.Popen
    W.subprocess.Popen = fake_popen
    try:
        W.launch_bot(["pythonw.exe", "main.py"], lambda *_: None)
        W.launch_watchdog(W.parse_args(["--window", "08:00-17:00"]),
                          lambda *_: None)
    finally:
        W.subprocess.Popen = real_popen

    assert len(launches) == 2, launches
    for kwargs in launches:
        assert kwargs.get("creationflags", 0) & W.CREATE_NO_WINDOW, kwargs
    print("24. powershell, taskkill и запуск без pythonw не показывают консоль: OK")


def check_launch_lock():
    """Двое заботятся об игре — запуск всё равно один.

    18.11 цикл сторожа и `--ensure` из планировщика одновременно увидели
    «игра лежит» и подняли две копии (19664 и 14100): в логе дважды было
    «игра поднялась», а в базу полезли два процесса. Замок запуска делает
    второй запуск ожиданием, а не копией.
    """
    with tempfile.TemporaryDirectory() as tmp:
        lock = Path(tmp) / "bot.launch"
        marker = Path(tmp) / "launched"
        logs = []
        args = types.SimpleNamespace(
            pid_file=str(Path(tmp) / "bot.pid"),
            heartbeat=str(Path(tmp) / "bot.heartbeat"),
            launch_lock=str(lock),
            wait=0.2,
            launch=[sys.executable, "-c",
                    "import pathlib,sys; pathlib.Path(sys.argv[1]).write_text('x')",
                    str(marker)],
        )
        # Свежий замок держит второй запуск: игра не поднимается.
        assert W.take_launch_lock(lock)
        assert not W.take_launch_lock(lock)
        assert W.start_bot(args, logs.append) is False
        assert not marker.exists(), "второй запуск не должен поднимать игру"
        assert any("запуск уже идёт" in line for line in logs), logs
        W.release_launch_lock(lock)

        # Просроченный замок (запускающий упал) не блокирует игру навсегда.
        lock.write_text("999", encoding="ascii")
        old = time.time() - W.LAUNCH_LOCK_STALE_SEC - 5
        os.utime(lock, (old, old))
        assert W.take_launch_lock(lock)
        W.release_launch_lock(lock)

        # Замок свободен — запуск идёт и виден по следу команды.
        W.start_bot(args, logs.append)
        assert marker.exists(), "свободный замок должен пропустить запуск"
    print("25. Замок запуска: двое заботятся — один поднимает: OK")


def main() -> int:
    check_decisions()
    check_memory_and_stuck_notice()
    check_home_mode()
    check_window()
    check_window_gates_watchdog()
    check_process_identity()
    check_paths_and_pythonw()
    check_child_windows_hidden()
    check_hot_cycle()
    check_pulse_io()
    check_actions()
    check_second_watchdog()
    check_dead_watchdog_taken_over()
    check_guard_files()
    check_outside_window_is_gentle()
    check_newer_code()
    check_task_installer()
    check_task_takeover()
    check_power_parser()
    check_task_trace()
    check_pid_of_another_user()
    check_task_launcher()
    check_supervisor_writes_pid()
    check_autologon()
    check_launch_lock()
    print("Сторож: все проверки пройдены. OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
