# -*- coding: utf-8 -*-
"""Сторож бота: страховка, что игра не умолкнет, пока владельца нет дома.

Как это устроено. Игра работает **всегда** — и ночью, когда над проектом идут
правки, и днём. Сторож же нужен только как страховка на рабочее время владельца
(окно по Москве, по умолчанию 8:00–17:00): в это время он следит, чтобы игра не
упала и не зависла, а когда окно закрывается — уходит сам, оставив игру работать
и никому не мешая. Дома (17:00–8:00) сторож спит: правки, перезапуски и опыты —
наше дело, и под ногами никто не путается.

Всё, кроме игры, — страховка на рабочее время владельца, и в 17:00 она уходит:

  * **игра** — работает круглосуточно; после жёсткого падения её поднимает либо
    сторож (в окне), либо задание планировщика (`--ensure` раз в пять минут);
  * **сторож** (цикл, 20 с) — только в окне: пульс, падения, зависания. Закрылось
    окно — сторож сам сворачивается, оставив игру работать;
  * **задание Windows** (`--ensure`, ключ `--trace`) — круглосуточно, но вне окна
    делает ровно одно: поднимает **лежащую** игру. Живую не трогает ничем — ни
    гасит, ни перезапускает, ни чинит «зависания», — чтобы не мешать правкам:
    дома работает только сам чат-бот. В окне оно ещё и следит, что сторож жив;
    вне окна, наоборот, лишнего сторожа убирает.

Одно исключение из «живую не трогаем» — сам код (20.10). Python читает файлы один
раз, при старте: до перезапуска игра держит в памяти старый код, а правка живёт
только в редакторе — проверена тестами, но не игрой. Запоминать это владельцу
нечем, поэтому сторож сравнивает свежесть модулей (`game/`, `screens/` и файлы в
корне) со временем старта игры (возраст `logs/bot.pid`) и перезапускает игру
сам — и в окне, и дома. Чтобы это не было суетой, правка должна улежаться: код
не меняется `CODE_SETTLE_SEC` секунд, и только тогда — один перезапуск на пачку
правок. Зависшую дома по-прежнему не трогают: перезапуск по коду — только у
игры с живым пульсом, а придержка (`--hold`) молчит и здесь.

Почему вне окна игру не гасят и не перезапускают. Дома мы работаем над проектом:
останавливаем игру, правим, поднимаем заново — иногда по многу раз за вечер.
Страховка, которая в это время «чинит» игру по протухшему пульсу, только мешала бы.
А «игра работает всегда» держится двумя правилами: лежащую поднимаем, а висящую
дольше трёх обычных сроков пульса (девять минут) — перезапускаем: наш собственный
перезапуск длится секунды и под это правило не попадает.
  * **`--hold`** — «идёт работа, игру не трогать»: нужен, если мы правим что-то
    серьёзное и не хотим, чтобы игру подняли посреди миграции. Снимается `--release`.
  * **`--home` / `--work`** — «хозяин дома», даже когда часы в рабочем окне. Часы
    для этого не главное: окно означает «хозяин на работе», а он вернулся с работы
    или ушёл пораньше — по времени это не узнать. Пока флаг стоит, всё обслуживание
    молчит (как вне окна): сторож уходит, задание лишь поднимает лежащую игру.
    Вернуть — `--work`.

Как понять, что игра жива. По двум пульсам, которые она обновляет сама
(`heartbeat_sweeper` в `game/sweepers.py`):

  * `logs/bot.heartbeat` — «цикл событий крутится». Свежесть важнее PID: у
    зависшей игры PID живой, и по одному PID сторож решил бы, что всё хорошо;
  * `logs/bot.vk` — «ВК отвечает». Домашний интернет отпадает на минуты, и по
    этому файлу сторож только пишет в лог: чужие провода перезапуском не лечатся,
    поллинг переподключится сам (см. `poll_loop` в main.py).

Разделение с игрой. Всё про сторожа лежит в `logs/ops/` (свой PID, пульс, лог,
флаги), всё про игру — в `logs/` (см. `runtime.py`). Перезапуск игры не трогает
сторожа и наоборот (для правок есть `bot_restart.bat` — он поднимает только игру);
связаны они флагом `logs/ops/bot.stop`: «сворачивайся» — игра видит и выходит сама,
а если за минуту не ответила, сторож гасит её силой.

Правила против горячего цикла: пауза между запусками растёт, а больше трёх
падений за десять минут — пауза на пять минут: значит дело не в случайном
падении (опечатка в правке, битый .env), и перезапуск каждые двадцать секунд лишь
мешает разбираться.

Запуск:
    pythonw scripts/watchdog.py                       # сторожить (в окне)
    python scripts/watchdog.py --ensure               # одноразовая страховка (её зовёт планировщик)
    python scripts/watchdog.py --once --dry-run       # сказать, что делал бы
    python scripts/watchdog.py --window 22:00-06:00   # другое окно (через полночь — можно)
    python scripts/watchdog.py --no-window            # сторожить круглосуточно
    python scripts/watchdog.py --restart-now          # перезапустить игру сейчас (после правок)
    python scripts/watchdog.py --stop-now             # погасить игру сейчас
    python scripts/watchdog.py --hold / --release     # «идёт работа, игру не трогать»
    python scripts/watchdog.py --home / --work       # «хозяин дома»: обслуживание молчит
"""
import argparse
import os
import shlex
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

# Пути берём из runtime: игра и сторож должны смотреть на одни и те же файлы.
from runtime import (  # noqa: E402  (путь проекта добавляется выше)
    BOT_CODE_PATH, BOT_HEARTBEAT_PATH, BOT_HOLD_FLAG, BOT_HOME_FLAG, BOT_PID_PATH,
    BOT_STOP_FLAG, BOT_VK_PATH,
    TASK_OUT_PATH, TASK_TRACE_PATH,
    WATCHDOG_HEARTBEAT_PATH, WATCHDOG_LOG_PATH, WATCHDOG_PID_PATH,
    code_files, code_fingerprint, read_code_stamp,
)

CONSOLE_LOG = ROOT / "logs" / "console.log"

# Дочерние консольные утилиты (`powershell`, `taskkill`) не должны показывать
# окно: сторож живёт под `pythonw`, и без этого флага каждое обращение к WMI
# (память игры спрашивается каждый цикл) открывало консоль на экране хозяина.
CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

CHECK_INTERVAL_SEC = 20
STALE_SEC = 180               # пульс старше этого — игра зависла
VK_OFFLINE_NOTICE_SEC = 300   # столько молчащий ВК уже стоит записать в лог
# Сколько памяти можно есть игре (МБ). Живой бот занимает около 110 МБ, тяжёлый
# бой с отчётом — втрое больше, то есть 1 ГБ — это девять нынешних объёмов и
# заведомо не «прыжок на минуту». Машина у игры своя, та же, что и у хозяина:
# медленная утечка со временем начинает мешать его работе, и заметить это
# можно только по тому, что компьютер подтормаживает. Порог выбран поэтому так,
# чтобы обычный всплеск его не пересекал, а перезапуск срабатывал сразу, без
# ожидания окна: выигрыш в памяти важнее потерянных пары минут переписки.
MEM_LIMIT_MB = 1024
# Правка кода — тоже повод перезапустить игру: живой бот держит в памяти тот код,
# что прочитал при старте, и до перезапуска играет по старому. Но не сразу:
# правка идёт пачкой (модуль, экран, проверки), и перезапуск посреди неё — суета.
# Столько секунд код должен не меняться, чтобы считаться улёгшимся.
CODE_SETTLE_SEC = 180
# Список модулей игры и их слепок живут в runtime: их пишет игра на старте
# (`runtime.write_code_stamp`), и сторож должен видеть ровно тот же набор.
# Как часто писать про зависшую игру вне окна. Самого вмешательства не будет
# (живого вне окна не трогаем — см. `duties`), но молчать о зависании тоже
# нельзя: до утра бот не отвечает, и это нигде не видно. Полчаса — достаточно
# редко, чтобы не забить лог, и достаточно ясно, чтобы заметить.
STUCK_NOTICE_SEC = 1800
START_WAIT_SEC = 45           # сколько ждать появления PID и пульса после запуска
STOP_WAIT_SEC = 60            # сколько ждать мягкой остановки перед убийством
# Замок запуска. Цикл сторожа и `--ensure` из планировщика могут одновременно
# увидеть «игра лежит» и оба нажать запуск: 18.11 так поднялись 19664 и 14100,
# и в логе дважды стояло «игра поднялась». Файл создаётся атомарно, поэтому
# второй запускающий ждёт результат первого, а не плодит копию. Срок годности —
# с запасом на ожидание остановки и подъёма: упавший запускающий не блокирует
# игру навсегда.
LAUNCH_LOCK_PATH = WATCHDOG_PID_PATH.parent / "bot.launch"
LAUNCH_LOCK_STALE_SEC = START_WAIT_SEC + STOP_WAIT_SEC + 30
HOT_CYCLE_WINDOW_SEC = 600
HOT_CYCLE_LIMIT = 3
HOT_CYCLE_PAUSE_SEC = 300
# Код Windows «отказано в доступе»: чужая копия процесса нам не по зубам, но она жива.
ERROR_ACCESS_DENIED = 5
LOG_MAX_BYTES = 2 * 1024 * 1024
TRACE_MAX_BYTES = 64 * 1024
CONSOLE_MAX_BYTES = 8 * 1024 * 1024   # консольный лог: один сосед, не стопка
# Куда обёртка задания уводит свой вывод: у `pythonw` консоли нет, и без этого
# падение проверки было не видно вообще — задание просто возвращало код 1, а причина
# нигде не записывалась (так оно и молчало пять суток).
TASK_OUT_MAX_BYTES = 256 * 1024
# Сколько сторож может молчать, оставаясь живым сторожем (три цикла — с запасом).
WATCHDOG_FRESH_SEC = 3 * CHECK_INTERVAL_SEC

# Рабочее окно сторожа по умолчанию — время владельца на работе. Считается по
# Москве независимо от часового пояса машины: в Москве с 2014 года нет перевода
# часов, поэтому смещение — просто +3 от UTC, без таблиц часовых поясов.
DEFAULT_WINDOW = "08:00-17:00"
MSK_OFFSET_HOURS = 3
MINUTES_IN_DAY = 24 * 60


def _now() -> float:
    return time.time()


def parse_window(text):
    """«08:00-17:00» → (480, 1020); None — окна нет (круглосуточно)."""
    if not text:
        return None
    try:
        left, right = text.split("-", 1)
        return (_minutes(left), _minutes(right))
    except (ValueError, AttributeError) as exc:
        raise SystemExit("окно непонятно: {!r} — жду «08:00-17:00»".format(text)) from exc


def _minutes(text):
    hours, _, mins = text.strip().partition(":")
    return int(hours) % 24 * 60 + int(mins or 0)


def in_window(now=None, window=None, offset_hours=MSK_OFFSET_HOURS) -> bool:
    """Открыто ли рабочее окно по Москве. `window=None` — круглосуточно."""
    if not window:
        return True
    start, end = window
    if start == end:
        return True
    local = time.gmtime((now if now is not None else _now()) + offset_hours * 3600)
    minute = local.tm_hour * 60 + local.tm_min
    if start < end:
        return start <= minute < end
    # Окно через полночь (например, 22:00–06:00): открыто по обе стороны от неё.
    return minute >= start or minute < end


def window_note(now=None, window=None) -> str:
    """Человеческая подпись окна: «сейчас в окне, до 17:00 МСК» и тому подобное."""
    if not window:
        return "круглосуточно"
    start, end = window
    local = time.gmtime((now if now is not None else _now()) + MSK_OFFSET_HOURS * 3600)
    minute = local.tm_hour * 60 + local.tm_min
    if in_window(now, window):
        return "в окне, до {}:{} МСК".format(end // 60, str(end % 60).zfill(2))
    return "вне окна (ждёт {}:{} МСК)".format(start // 60, str(start % 60).zfill(2))


def window_state(window_text=DEFAULT_WINDOW, now=None) -> str:
    """Строка для отчёта: какое окно и что сейчас — «в окне» или «вне»."""
    window = parse_window(window_text)
    if not window:
        return "круглосуточно"
    return "{} МСК · сейчас {}".format(window_text, window_note(now, window))


def write_pulse(path, now=None):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(str(int(now if now is not None else _now())), encoding="ascii")


def write_pid(path, pid=None):
    """Записать свой номер: по нему страховка понимает, что сторож уже стоит.

    Без этого файла `watchdog_alive` никогда никого не находил, и задание в окне
    поднимало **второго** сторожа рядом с первым — вдвоём они бы вдвоём же решали,
    что игра зависла. Тесты этого не видели: там файл с номером писали руками.
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(str(int(pid if pid is not None else os.getpid())), encoding="ascii")


def pulse_age(path, now=None) -> float:
    """Сколько секунд назад файл-пульс обновлялся; None — файла нет или он битый."""
    try:
        stamp = int(Path(path).read_text(encoding="ascii").strip())
    except (OSError, ValueError):
        return None
    return max(0.0, (now if now is not None else _now()) - stamp)


def mtime_age(path, now=None):
    """Сколько секунд назад файл менялся; None — файла нет. Возраст pid-файла —
    это возраст запущенной игры: свежий файл значит «её только что подняли»."""
    try:
        stamp = Path(path).stat().st_mtime
    except OSError:
        return None
    return max(0.0, (now if now is not None else _now()) - stamp)


def latest_code_change(root=ROOT, now=None):
    """Самый свежий модуль игры: `(путь, возраст в секундах)`.

    Нет файлов — `(None, None)`: пустой каталог не повод перезапускать игру.
    """
    newest, newest_path = None, None
    for path in code_files(root):
        try:
            stamp = path.stat().st_mtime
        except OSError:
            continue
        if newest is None or stamp > newest:
            newest, newest_path = stamp, path
    if newest is None:
        return None, None
    return newest_path, max(0.0, (now if now is not None else _now()) - newest)


def code_since_start(root=ROOT, stamp_path=BOT_CODE_PATH, game_age=None, now=None):
    """Что в коде разошлось с тем, что держит игра: `(изменённые, возраст правки)`.

    Сравнивается **содержимое** (sha1), а не время файла: `git checkout`, `touch`
    и восстановление файла из резервной копии меняют время, не меняя ни одного
    знака, и перезапускать из-за них игру незачем. Слепок пишет сама игра на
    старте (`runtime.write_code_stamp`) — в нём ровно то, что ушло в память.

    Изменённые идут от самой свежей правки к самой старой; возраст правки —
    возраст mtime самого свежего из них (по нему решается, улежалась ли она).
    Бывает None: остались только удалённые модули — у них времени нет.

    Слепка нет (игра старше 20.10 или его унёс уборщик) — работает прежнее
    правило: самый свежий модуль против возраста pid-файла.
    """
    now = now if now is not None else _now()
    stamp = read_code_stamp(stamp_path) if stamp_path else None
    if stamp is None:
        path, age = latest_code_change(root, now=now)
        if path is None or game_age is None or age is None or age >= game_age:
            return [], None
        return [path], age
    current = code_fingerprint(root)
    ages = []
    for rel in sorted(set(stamp) | set(current)):
        if stamp.get(rel) == current.get(rel):
            continue
        try:
            ages.append((max(0.0, now - (Path(root) / rel).stat().st_mtime), rel))
        except OSError:
            ages.append((None, rel))       # модуль удалён — времени у него нет
    if not ages:
        return [], None
    ages.sort(key=lambda item: (item[0] is None, item[0] or 0.0))
    return [rel for _age, rel in ages], ages[0][0]


def code_ready(changed, code_age, settle=CODE_SETTLE_SEC) -> bool:
    """Код разошёлся с загруженным и правка уже улежалась?"""
    if not changed:
        return False
    if settle and code_age is not None and code_age < settle:
        return False
    return True


def ago_text(seconds) -> str:
    """«95 с» / «12 мин» / «2.5 ч» — возраст в человеческих словах."""
    seconds = int(seconds or 0)
    if seconds < 120:
        return "{} с".format(seconds)
    if seconds < 7200:
        return "{} мин".format(seconds // 60)
    return "{} ч".format(round(seconds / 3600, 1))


def code_note_text(changed, code_age, game_age, root=ROOT) -> str:
    """Почему перезапуск: какие модули разошлись с загруженными и когда."""
    names = []
    for path in changed or []:
        name = str(path)
        try:
            name = str(Path(path).relative_to(Path(root)))
        except (ValueError, TypeError):
            pass
        names.append(name.replace("\\", "/"))
    head = names[0] if names else "?"
    tail = " (и ещё {})".format(len(names) - 1) if len(names) > 1 else ""
    when = ("изменён {} назад".format(ago_text(code_age))
            if code_age is not None else "удалён")
    return "код разошёлся с загруженным: «{}»{} {}, игра поднята {} назад".format(
        head, tail, when, ago_text(game_age))


def _open_process(pid):
    """Процесс на чтение сведений: (handle, код ошибки). Отдельно — её видит тест."""
    import ctypes
    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    handle = ctypes.windll.kernel32.OpenProcess(
        PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
    return handle, (0 if handle else ctypes.windll.kernel32.GetLastError())


def pid_alive(pid) -> bool:
    """Жив ли процесс с данным PID (та же проверка, что в main.py).

    Отказ в доступе (ошибка 5) — это НЕ «мёртв»: процесс заведён другим
    пользователем (например, SYSTEM), и открыть его нам не дают. Считать такой
    процесс мёртвым опаснее всего — сторож поднимал второго бота рядом с живым, и
    две копии начинали вместе читать одни и те же события ВК. Ровно это и вышло
    16.09: игру подняло задание от SYSTEM, а обычный перезапуск поднял вторую.
    Поэтому «не проверить» читаем как «скорее жив»: лишняя копия хуже, чем пропуск.
    """
    if pid is None:
        return False
    if os.name == "nt":
        import ctypes
        handle, error = _open_process(pid)
        if handle:
            ctypes.windll.kernel32.CloseHandle(handle)
            return True
        return error == ERROR_ACCESS_DENIED
    try:
        os.kill(int(pid), 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def read_pid(pid_file):
    """PID из файла; None — файла нет или он битый."""
    try:
        return int(Path(pid_file).read_text(encoding="ascii").strip())
    except (OSError, ValueError):
        return None


def process_command_line(pid):
    """Командная строка процесса; None — если узнать не вышло."""
    if os.name != "nt":
        try:
            return Path("/proc/{}/cmdline".format(int(pid))).read_bytes().decode(
                "utf-8", "replace")
        except OSError:
            return None
    script = ('Get-CimInstance Win32_Process -Filter "ProcessId={}" | '
              "Select-Object -ExpandProperty CommandLine").format(int(pid))
    try:
        result = subprocess.run(["powershell", "-NoProfile", "-Command", script],
                                capture_output=True, timeout=20,
                                creationflags=CREATE_NO_WINDOW)
    except (OSError, subprocess.SubprocessError):
        return None
    # Кодировка ответа — консольная (cp866/UTF-8), но нам нужен только ASCII-обрывок
    # «main.py», он выживает при любой из них.
    return (result.stdout or b"").decode("utf-8", "replace").strip() or None


def process_owner(pid):
    """Чей это процесс: «ДОМ\\хозяин» или None, если узнать не вышло.

    Нужен там, где важно, **кто** поднял игру. У игры может быть не один хозяин:
    задание от SYSTEM или от старой учётной записи поднимает свою копию, а наша её
    не открывает и потому считает живой (`pid_alive`), то есть вторая копия живёт, и
    никто этого не замечает. Ровно это и случилось 16.09 — игру подняло задание от
    SYSTEM, а обычный перезапуск поднял вторую рядом с ней.
    """
    if not pid or os.name != "nt":
        return None
    script = ('$o = Get-CimInstance Win32_Process -Filter "ProcessId={}" | '
              "Invoke-CimMethod -MethodName GetOwner; "
              "if ($o) {{ $o.Domain + '\\' + $o.User }}").format(int(pid))
    try:
        result = subprocess.run(["powershell", "-NoProfile", "-Command", script],
                                capture_output=True, timeout=20,
                                creationflags=CREATE_NO_WINDOW)
    except (OSError, subprocess.SubprocessError):
        return None
    text = (result.stdout or b"").decode("utf-8", "replace").strip()
    # У служб и SYSTEM имени не спросить вовсе: Windows отвечает пустой строкой
    # («\» без имени). Это не имя пользователя — значит и не «то же самое».
    if not text.split("\\")[-1].strip():
        return None
    return text


def process_memory_mb(pid):
    """Сколько памяти ест процесс, МБ. None — узнать не вышло (или не Windows).

    Тот же Windows-CIM, что и для командной строки: `WorkingSetSize` лежит в
    одном запросе с ней, а лишней зависимости (psutil) в проект не тянем.
    """
    if not pid or os.name != "nt":
        return None
    script = ('Get-CimInstance Win32_Process -Filter "ProcessId={}" | '
              "Select-Object -ExpandProperty WorkingSetSize").format(int(pid))
    try:
        result = subprocess.run(["powershell", "-NoProfile", "-Command", script],
                                capture_output=True, timeout=20,
                                creationflags=CREATE_NO_WINDOW)
    except (OSError, subprocess.SubprocessError):
        return None
    text = (result.stdout or b"").decode("utf-8", "replace").strip()
    try:
        return int(int(text) / (1024 * 1024))
    except ValueError:
        return None      # процесса нет или ответ пустой — это не «ноль мегабайт»


def is_game_bot(pid):
    """Тот ли это процесс, которого мы растим: True / False / None (не проверить).

    Номер процесса Windows отдаёт повторно, поэтому перед убийством спрашиваем у
    системы командную строку: у игры в ней есть `main.py`. Чужой процесс с тем же
    номером трогать нельзя, иначе сторож прибьёт что попало.
    """
    if not pid:
        return None
    line = process_command_line(pid)
    if line is None:
        return None
    return "main.py" in line


def rotate_if_big(path, limit):
    """Большой файл — в соседа с суффиксом `.1.log`: логи заданий растут вечно."""
    path = Path(path)
    try:
        if path.exists() and path.stat().st_size > limit:
            shutil.move(str(path), str(path.with_suffix(".1.log")))
    except OSError:
        pass


def trace_line(text, path=TASK_TRACE_PATH, now=None):
    """След пуска задания: одна короткая строка на пуск.

    Нужен затем, что молчание сторожа неотличимо от несработавшего задания: тихий
    пуск (чинить было нечего) и неслучившийся выглядят одинаково — ни строчки в
    логе. Этот файл отвечает на вопрос «задание вообще запускалось?» и хранит
    последние полторы тысячи пусков.
    """
    path = Path(path)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        rotate_if_big(path, TRACE_MAX_BYTES)
        stamp = time.strftime("%Y-%m-%d %H:%M:%S",
                              time.localtime(now if now is not None else _now()))
        with path.open("a", encoding="utf-8") as handle:
            handle.write("{} {}\n".format(stamp, text))
    except OSError:
        pass


def watchdog_alive(own_pid=WATCHDOG_PID_PATH, own_heartbeat=WATCHDOG_HEARTBEAT_PATH,
                   stale=WATCHDOG_FRESH_SEC):
    """PID сторожа — если он и жив, и стучит пульсом; иначе None.

    Одного PID мало: после жёсткого убийства файл остаётся, а номер Windows скоро
    отдаёт другому процессу — тогда живой сторож счёл бы себя лишним, а задание-
    страховка никогда бы не заступило. Пульс пишет только сторож.
    """
    pid = read_pid(own_pid)
    if not pid or not pid_alive(pid):
        return None
    age = pulse_age(own_heartbeat)
    if age is None or age > stale:
        return None
    return pid


def hot_cycle_stop(starts, now, window=HOT_CYCLE_WINDOW_SEC, limit=HOT_CYCLE_LIMIT):
    """Пора перестать перезапускать? Возвращает (свежие попытки, вердикт)."""
    recent = [t for t in starts if now - t < window]
    return recent, len(recent) >= limit


def decide(pid_live, heartbeat_age, vk_age, stale=STALE_SEC,
           vk_offline=VK_OFFLINE_NOTICE_SEC, mem_mb=None, mem_limit=MEM_LIMIT_MB,
           code_changed=(), code_age=None, code_settle=CODE_SETTLE_SEC) -> str:
    """Что делать с игрой: «start» / «restart» / «offline» / «ok».

    Отдельной функцией — потому что решение здесь самое спорное место сторожа, и
    его надо уметь проверить без процессов и файлов (см. `test_watchdog.py`).

    Расписание в решении не участвует: игру не гасят никогда, окно решает только,
    работает ли сам сторож.

    Память проверяется раньше пульса и без окна: съевший лимит процесс вреднее
    зависшего (зависший хоть тишина, а этот отнимает у хозяина его машину), а
    ждать утра тут незачем — терять минуты переписки дешевле. `mem_limit=0`
    выключает проверку вовсе.

    Устаревший код — третья причина перезапуска: модуль в проекте разошёлся с
    тем, что игра держит в памяти. Стоит она после памяти и пульса (те беды
    виднее) и до молчащего ВК: перезапуск сеть не лечит, а новый код без
    перезапуска не работает вовсе. Сколько правка должна улежаться — `code_settle`.
    """
    if not pid_live:
        return "start"
    if mem_limit and mem_mb is not None and mem_mb > mem_limit:
        return "restart"
    if heartbeat_age is None or heartbeat_age > stale:
        return "restart"
    if code_ready(code_changed, code_age, code_settle):
        return "restart"
    if vk_age is not None and vk_age > vk_offline:
        return "offline"
    return "ok"


def stuck_notice_due(age, notice=STUCK_NOTICE_SEC) -> bool:
    """Пора ли написать про зависшую игру (раз в `notice` секунд её простоя).

    Считается от возраста пульса, а не от «когда последний раз писали»: `--ensure`
    живёт пять минут и уходит, память между запусками не переживает. Получается
    ровно одна строка на полчаса непрерывного зависания — и ни одной, если бот
    просто переписывался.
    """
    return age is not None and age > STALE_SEC and int(age // notice) > 0


def kill_bot(pid, log_line) -> bool:
    """Погасить игру силой: на Windows — taskkill, иначе SIGTERM."""
    if not pid:
        return False
    known = is_game_bot(pid)
    if known is False:
        log_line("PID {} — не игра (чужая командная строка), не трогаю".format(pid))
        return False
    if known is None:
        log_line("PID {}: командную строку узнать не вышло — верю pid-файлу".format(pid))
    log_line("гашу игру PID {}".format(pid))
    try:
        if os.name == "nt":
            subprocess.run(["taskkill", "/F", "/PID", str(pid)],
                           capture_output=True, check=False,
                           creationflags=CREATE_NO_WINDOW)
        else:
            os.kill(int(pid), signal.SIGTERM)
    except Exception as exc:
        log_line("не удалось погасить PID {}: {}".format(pid, exc))
        return False
    for _ in range(30):
        if not pid_alive(pid):
            return True
        time.sleep(0.5)
    return not pid_alive(pid)


def stop_bot(pid, log_line, stop_flag=BOT_STOP_FLAG) -> bool:
    """Погасить игру по-хорошему: флаг, ожидание, и только потом сила."""
    stop_flag = Path(stop_flag)
    if not pid:
        return True
    known = is_game_bot(pid)
    if known is False:
        log_line("PID {} — не игра, флаг остановки не пишу".format(pid))
        return False
    stop_flag.parent.mkdir(parents=True, exist_ok=True)
    asked = pulse_age(stop_flag)
    if asked is not None and asked < STOP_WAIT_SEC:
        # Остановку уже просят — цикл и разовая команда могут сойтись на одной игре.
        log_line("остановку уже просят ({:.0f} с назад) — жду".format(asked))
    else:
        stop_flag.write_text(str(int(_now())), encoding="ascii")
        log_line("прошу игру остановиться (флаг {})".format(stop_flag.name))
    deadline = _now() + STOP_WAIT_SEC
    while _now() < deadline:
        if not pid_alive(pid):
            stop_flag.unlink(missing_ok=True)
            log_line("игра свернулась сама за {} с".format(
                int(STOP_WAIT_SEC - (deadline - _now()))))
            return True
        time.sleep(1)
    log_line("за {} с не свернулась — гашу принудительно".format(STOP_WAIT_SEC))
    killed = kill_bot(pid, log_line)
    stop_flag.unlink(missing_ok=True)
    return killed


def pythonw():
    """Интерпретатор без консоли: под ним не открывается лишнее окно."""
    exe = Path(sys.executable)
    quiet = exe.with_name("pythonw.exe")
    return str(quiet) if quiet.exists() else str(exe)


def take_launch_lock(path=LAUNCH_LOCK_PATH, stale=LAUNCH_LOCK_STALE_SEC,
                     now=None) -> bool:
    """Взять замок запуска: True — наш, False — игру уже поднимает кто-то другой.

    Замок — обычный файл, созданный с `O_EXCL`: у двух запускающих один и тот же
    вызов не пройдёт. Просроченный замок (запускающий упал) снимаем, но только
    если его не успели пересоздать: сверяем время и inode до удаления.
    """
    path = Path(path)
    now = now if now is not None else _now()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
    except OSError:
        return True                       # не смогли завести файл — не мешаем игре
    for _ in range(2):
        try:
            handle = os.open(str(path), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            age = mtime_age(path, now)
            if age is not None and age <= stale:
                return False
            try:
                first = path.stat()
                second = path.stat()
                if (first.st_mtime, first.st_ino) != (second.st_mtime, second.st_ino):
                    continue
                path.unlink()
            except OSError:
                return False
            continue
        except OSError:
            return True
        try:
            os.write(handle, str(os.getpid()).encode("ascii"))
        finally:
            os.close(handle)
        return True
    return False


def release_launch_lock(path=LAUNCH_LOCK_PATH) -> None:
    """Отпустить замок запуска: только тот, кто его взял, зовёт это."""
    try:
        Path(path).unlink()
    except OSError:
        pass


def start_bot(args, log_line) -> bool:
    """Поднять игру ровно один раз, даже если о ней заботятся двое.

    Проверка «жива ли» до замка — только быстрый путь. Решает замок: между
    проверкой и запуском второй сторож успевает увидеть ту же лежащую игру.
    """
    pid = read_pid(args.pid_file)
    if pid_alive(pid):
        log_line("игра уже работает: PID {} — ничего не делаю".format(pid))
        return True
    lock = args.launch_lock
    if not take_launch_lock(lock):
        log_line("запуск уже идёт — второй не делаю, жду")
        started = wait_for_bot(args.pid_file, args.heartbeat, None, wait=args.wait)
        if started:
            log_line("игру поднял другой запуск: PID {}".format(
                read_pid(args.pid_file)))
        else:
            log_line("запуск не дождался игры за {} с".format(int(args.wait)))
        return started
    try:
        # Пока брали замок, первый запуск мог успеть поднять игру и записать PID.
        pid = read_pid(args.pid_file)
        if pid_alive(pid):
            log_line("игра уже работает: PID {} — второй не нужен".format(pid))
            return True
        launch_bot(_launch_from(args), log_line)
        return wait_for_bot(args.pid_file, args.heartbeat, log_line, wait=args.wait)
    finally:
        release_launch_lock(lock)


def launch_bot(launch_cmd, log_line):
    """Запустить игру отдельным процессом, как это делает `scripts/run_my_rpg.py`."""
    CONSOLE_LOG.parent.mkdir(parents=True, exist_ok=True)
    # Консольный лог никто не крутит, а туда падает всё, что бот печатает мимо
    # bot.log (ошибки vkbottle в том числе). За месяц-другой он съест место на
    # машине, которая и так не резиновая. Старый уезжает в console.1.log;
    # уже запущенный бот продолжает писать в переименованный файл — это
    # ровно то, что нужно: его вывод не теряется и новый лог не растёт.
    rotate_if_big(CONSOLE_LOG, CONSOLE_MAX_BYTES)
    console = CONSOLE_LOG.open("a", encoding="utf-8")
    try:
        process = subprocess.Popen(
            launch_cmd,
            cwd=str(ROOT),
            shell=isinstance(launch_cmd, str),
            stdin=subprocess.DEVNULL,
            stdout=console,
            stderr=subprocess.STDOUT,
            creationflags=(getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
                           | CREATE_NO_WINDOW),
            close_fds=True,
        )
    finally:
        console.close()
    shown = launch_cmd if isinstance(launch_cmd, str) else " ".join(launch_cmd)
    log_line("запускаю игру: {} (PID {})".format(shown, process.pid))
    return process


def launch_watchdog(args, log_line):
    """Запустить сторожа отдельным процессом — так его поднимает задание."""
    command = [pythonw(), str(ROOT / "scripts" / "watchdog.py"),
               "--interval", str(args.interval)]
    if args.no_window:
        command.append("--no-window")
    else:
        command += ["--window", args.window]
    process = subprocess.Popen(
        command, cwd=str(ROOT), stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        creationflags=(getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
                       | CREATE_NO_WINDOW),
        close_fds=True,
    )
    log_line("поднимаю сторожа на окно {} (PID {})".format(args.window, process.pid))
    return process


def wait_for_bot(pid_file=BOT_PID_PATH, heartbeat=BOT_HEARTBEAT_PATH,
                 log_line=None, wait=START_WAIT_SEC) -> bool:
    """Дождаться PID и первого пульса: иначе решим, что игра не поднялась."""
    started = _now()
    seen_pid = None
    while _now() - started < wait:
        pid = read_pid(pid_file)
        if pid and pid_alive(pid):
            seen_pid = pid
            age = pulse_age(heartbeat)
            if age is not None and age < wait:
                if log_line:
                    log_line("игра поднялась: PID {}".format(pid))
                return True
        time.sleep(0.5)
    if seen_pid:
        if log_line:
            log_line("игра поднялась: PID {} (пульс ещё не появился)".format(seen_pid))
        return True
    return False


class Logger:
    """Свой лог сторожа: лог игры пишет сама игра, и её падение не оставит следа."""

    def __init__(self, path=WATCHDOG_LOG_PATH):
        self.path = Path(path)

    def __call__(self, text):
        line = "{} {}\n".format(time.strftime("%Y-%m-%d %H:%M:%S"), text)
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            if self.path.exists() and self.path.stat().st_size > LOG_MAX_BYTES:
                shutil.move(str(self.path), str(self.path.with_suffix(".1.log")))
            with self.path.open("a", encoding="utf-8") as handle:
                handle.write(line)
        except OSError:
            pass
        try:
            print(line.rstrip(), flush=True)
        except (OSError, ValueError):
            # Под pythonw stdout нет вовсе — лог и так записан в файл.
            pass


def _launch_from(args):
    if isinstance(args.launch, str):
        return shlex.split(args.launch)
    return args.launch


def run_manual(args, log_line) -> int:
    """Ручные команды: поднять, погасить, перезапустить игру или отложить её."""
    if args.home or args.work:
        return switch_home(args, log_line, home=args.home)
    if args.hold:
        Path(args.hold_flag).parent.mkdir(parents=True, exist_ok=True)
        Path(args.hold_flag).write_text(str(int(_now())), encoding="ascii")
        log_line("руки прочь: игру не трогаю, пока стоит {} (снять: --release)".format(
            Path(args.hold_flag).name))
        return 0
    if args.release:
        if Path(args.hold_flag).exists():
            Path(args.hold_flag).unlink()
            log_line("работа закончена: игру снова стерегу ({})".format(
                Path(args.hold_flag).name))
        return 0
    if args.start_now or args.restart_now:
        pid = read_pid(args.pid_file)
        if args.restart_now and pid_alive(pid):
            stop_bot(pid, log_line, stop_flag=args.stop_flag)
        elif args.restart_now:
            log_line("игры и так нет — просто поднимаю")
        start_bot(args, log_line)
        return 0
    if args.stop_now:
        stop_bot(read_pid(args.pid_file), log_line, stop_flag=args.stop_flag)
        return 0
    return -1


def _hold_requested(args) -> bool:
    return Path(args.hold_flag).exists()


def _home_requested(args) -> bool:
    return Path(args.home_flag).exists()


def switch_home(args, log_line, home: bool) -> int:
    """Переключить «хозяин дома» и сразу привести всё в порядок.

    Одного флага мало: сторож к этому моменту может уже стоять, а задание
    планировщика продолжит его поднимать. Поэтому после переключения идёт обычный
    `--ensure` — он лишнего сторожа уберёт, а лежащую игру (буди она упала в эту
    секунду) поднимет.
    """
    flag = Path(args.home_flag)
    if home:
        flag.parent.mkdir(parents=True, exist_ok=True)
        flag.write_text(str(int(_now())), encoding="ascii")
        log_line("хозяин дома: сторож уходит, игру не трогаю (вернуть: --work)")
    else:
        flag.unlink(missing_ok=True)
        log_line("хозяин за работой: снова стережу игру")
    return run_ensure(args, log_line)


def duties(args, log_line, starts, offline_noted, pause_until, quiet=False):
    """Один проход заботы об игре. Возвращает (новые starts, offline_noted, пауза).

    Общая часть для цикла и для одноразового `--ensure`: и там и там надо решить,
    поднимать ли игру, чинить ли зависшую, жаловаться ли на молчащий ВК.

    `quiet` — режим `--ensure` вне окна, когда владелец дома. Тогда делается ровно
    одно дело, и оно не про обслуживание, а про главное: если игра **лежит**, её
    надо поднять (чат-бот обязан работать круглосуточно). Всё остальное — сторожа,
    починка зависаний, перезапуски по протухшему пульсу — только в окне: дома и то,
    и другое мешало бы правкам, а разбираться с ними хозяин может и сам, он рядом.
    Исключение — устаревший код: он и дома повод перезапустить живую игру
    (`code_ready`), иначе правку игроки не увидят до утра.
    """
    if _hold_requested(args):
        if not quiet:
            log_line("идут работы — игру не трогаю (снять: --release)")
        return starts, offline_noted, pause_until
    pid = read_pid(args.pid_file)
    alive = pid_alive(pid)
    age = pulse_age(args.heartbeat)
    game_age = mtime_age(args.pid_file) if alive else None
    code_changed, code_age = [], None
    if args.code_check and alive:
        code_changed, code_age = code_since_start(args.code_root, args.code_stamp,
                                                  game_age)
    if quiet:
        if alive:
            # Живая игра дома неприкосновенна: ни перезапуска по протухшему пульсу,
            # ни починки «зависания» — под нашими правками бот и сам выглядит
            # притихшим, и лезть в него в это время нечем.
            #
            # Исключение одно, и оно про сам код: пока игру не перезапустили, она
            # играет по старому — правка проверена тестами, но не игрой. Помнить
            # про перезапуск владельцу нечем, поэтому сторож делает его сам, но
            # только если правка улежалась (`args.code_settle`) и игра на ногах:
            # зависшую дома по-прежнему не трогаем.
            if (code_ready(code_changed, code_age, args.code_settle)
                    and not (age is not None and age > args.stale)):
                action = "restart"
                vk_age = None
                mem_mb = None
            else:
                # Но и не молчим: зависший бот до утра не отвечает, а снаружи это
                # нигде не видно — процесс-то жив. Одна строка в полчаса простоя
                # стоит того, чтобы про зависание узнали, а не обнаружили утром.
                if stuck_notice_due(age):
                    log_line("вне окна: пульс старше {} с ({} с) — игра зависла, "
                             "но её не трогаю (вне окна)".format(args.stale, int(age)))
                return starts, offline_noted, pause_until
        else:
            log_line("вне окна: игра лежала — поднимаю")
            action = "start"
            vk_age = None
            mem_mb = None
    else:
        vk_age = pulse_age(args.vk_pulse)
        mem_mb = process_memory_mb(pid) if alive else None
        action = decide(alive, age, vk_age, stale=args.stale,
                        mem_mb=mem_mb, mem_limit=args.mem_limit,
                        code_changed=code_changed, code_age=code_age,
                        code_settle=args.code_settle)
        if action == "ok":
            return starts, False, pause_until
        if action == "offline":
            if not offline_noted:
                log_line("ВК молчит {} мин, пульс свежий — игра жива, жду сеть".format(
                    int((vk_age or 0) / 60)))
            return starts, True, pause_until

    # start / restart
    if pause_until and _now() < pause_until:
        if args.once or args.ensure:
            log_line("пауза после частых падений — игру не трогаю")
        return starts, offline_noted, pause_until
    pause_until = 0.0
    starts, too_many = hot_cycle_stop(starts, _now())
    if too_many:
        log_line("игра падает снова и снова — пауза {} мин: смотрю, но не трогаю".format(
            int(HOT_CYCLE_PAUSE_SEC / 60)))
        return [], offline_noted, _now() + HOT_CYCLE_PAUSE_SEC
    reason = ""
    if action == "restart":
        if mem_mb is not None and args.mem_limit and mem_mb > args.mem_limit:
            reason = "игра ест {} МБ при пороге {} — машина хозяина не резиновая".format(
                mem_mb, args.mem_limit)
        elif age is None:
            reason = "пульса нет вовсе — считаю игру зависшей"
        elif age > args.stale:
            reason = "пульс старше {} с ({} с) — игра зависла".format(args.stale, int(age))
        elif code_changed:
            reason = code_note_text(code_changed, code_age, game_age, args.code_root)
        else:
            reason = "решено перезапустить"
        if quiet:
            reason = "вне окна: " + reason
    if args.dry_run:
        log_line("(сухой прогон) сделал бы: {} (PID {} · пульс {}){}".format(
            "перезапуск" if action == "restart" else "запуск", pid,
            "нет" if age is None else "{} с".format(int(age)),
            " · " + reason if reason else ""))
        return starts, offline_noted, pause_until
    if action == "restart":
        log_line(reason + " — перезапускаю")
        stop_bot(pid, log_line, stop_flag=args.stop_flag)
    starts.append(_now())
    start_bot(args, log_line)
    return starts, offline_noted, pause_until


def run_ensure(args, log_line) -> int:
    """`--ensure`: страховка для планировщика и автозагрузки.

    Игру поднимаем всегда — она должна работать круглосуточно. Всё остальное живёт
    только в окне (пока владелец на работе): сторожа поднимаем в окне и убираем вне
    его, а к игре вне окна приходит бережно (`quiet`) — лежащую поднимет, живую не
    тронет ничем. Итог простой и его стоит помнить: дома работает только сам
    чат-бот, вся обслуга при нём стоит.
    """
    window = None if args.no_window else parse_window(args.window)
    home = _home_requested(args)
    # Часы — не единственный повод молчать. Хозяин возвращается с работы и уходит
    # пораньше, и в обоих случаях обслуживание ему сейчас не нужно, а время
    # владельца о том не знает: «хозяин дома» сильнее окна.
    opened = in_window(window=window) and not home
    was_pid = read_pid(args.pid_file)
    was_alive = pid_alive(was_pid)
    hold = _hold_requested(args)
    # Вне окна забота ровно одна и она про главное: поднять лежащую игру. Ни гасить,
    # ни перезапускать, ни чинить «зависшую» страховка в это время не вправе — дома
    # правки и перезапуски наши.
    duties(args, log_line, [], False, 0.0, quiet=not opened)
    started_watchdog = False
    running = None
    if not opened:
        running = watchdog_alive(args.own_pid, args.own_heartbeat)
        if running:
            log_line("{}: сторож ещё жив (PID {}) — прошу его уйти".format(
                "хозяин дома" if home else "вне окна", running))
            if not args.dry_run:
                _retire(running, args, log_line)
    else:
        running = watchdog_alive(args.own_pid, args.own_heartbeat,
                                 stale=max(3 * args.interval, WATCHDOG_FRESH_SEC))
        # Под придержкой сторож не нужен: он всё равно ничего не делает, только
        # живёт и строчит в лог. Поднимать его — значит через пять минут получить
        # ровно то, от чего придержка и отгораживала.
        if not running and not hold:
            if args.dry_run:
                log_line("(сухой прогон) поднял бы сторожа на окно {}".format(args.window))
            else:
                launch_watchdog(args, log_line)
                started_watchdog = True
    # Свой вывод задание пишет в тот же каталог: подрастёт — уйдёт в `.1.log`.
    rotate_if_big(TASK_OUT_PATH, TASK_OUT_MAX_BYTES)
    now_pid = read_pid(args.pid_file)
    if args.trace and not args.dry_run:
        trace_line("{}: {} · игра {} · сторож {}".format(
            args.trace_tag,
            "дома" if home else ("в окне" if opened else "вне окна"),
            game_state_note(hold, was_pid, now_pid, was_alive, pid_alive(now_pid)),
            "поднят" if started_watchdog else ("работал" if running else "не нужен")))
    return 0


def game_state_note(hold, was_pid, now_pid, was_alive, now_alive) -> str:
    """Что стало с игрой за проход — для следа пуска.

    «не трогана» — жива и та же; «перезапущена» — номер сменился (правка кода,
    память, зависание); «поднята» — лежала и встала; «лежит» — так и не встала.
    Без этой разницы след врал бы после правки: игра перезапущена, а в следе
    «не трогана» — ровно так и вышло 20.10 с первым перезапуском по коду.
    """
    if hold:
        return "держит придержка"
    if now_alive and was_alive:
        return "не трогана" if was_pid == now_pid else "перезапущена"
    return "поднята" if now_alive else "лежит"


def _retire(pid, args, log_line):
    """Попросить лишнего сторожа уйти: он проверяет окно сам, но не всегда успевает."""
    known = None
    line = process_command_line(pid)
    if line is not None:
        known = "watchdog.py" in line
    if known is False:
        log_line("PID {} — не сторож, не трогаю".format(pid))
        return False
    try:
        if os.name == "nt":
            subprocess.run(["taskkill", "/F", "/PID", str(pid)],
                           capture_output=True, check=False,
                           creationflags=CREATE_NO_WINDOW)
        else:
            os.kill(int(pid), signal.SIGTERM)
    except Exception as exc:
        log_line("не удалось убрать сторожа PID {}: {}".format(pid, exc))
        return False
    Path(args.own_pid).unlink(missing_ok=True)
    Path(args.own_heartbeat).unlink(missing_ok=True)
    return True


def watch(args) -> int:
    log_line = Logger(args.log)
    window = None if args.no_window else parse_window(args.window)
    launch_cmd = _launch_from(args)

    manual = run_manual(args, log_line)
    if manual >= 0:
        return manual
    if args.ensure:
        return run_ensure(args, log_line)

    # Живой сторож уже есть? Второй не нужен: сторожить вдвоём — значит вдвоём же
    # решать, что игра зависла. Разовый проход при этом не мешает.
    running = watchdog_alive(args.own_pid, args.own_heartbeat,
                             stale=max(3 * args.interval, WATCHDOG_FRESH_SEC))
    if running and running != os.getpid():
        if args.once:
            log_line("сторож уже работает: PID {} — проверять нечего".format(running))
            return 0
        log_line("сторож уже работает: PID {} — второй не нужен".format(running))
        return 1

    # Строку о старте пишет только тот, кто встаёт надолго: разовые проходы
    # (`--once`, `--ensure`) молчат, когда делать нечего, — иначе лог сторожа
    # превращался бы в двести строк «ничего не произошло» в сутки.
    if not args.once:
        if not args.dry_run:
            write_pid(args.own_pid)
        log_line("сторож встал: окно {} · пульс {} · интервал {} с{}".format(
            window_note(window=window) if window else "круглосуточно",
            Path(args.heartbeat).name, args.interval,
            " · сухой прогон" if args.dry_run else ""))

    starts = []
    offline_noted = False
    pause_until = 0.0
    first = True
    while True:
        if not first and (not in_window(window=window) or _home_requested(args)):
            # Окно закрылось или хозяин дома: уходим, но не раньше, чем убедимся,
            # что игра на ногах — она-то работает круглосуточно. Дома последнюю
            # проверку делаем бережно: поднимаем лежащую и больше ничего.
            home = _home_requested(args)
            duties(args, log_line, [], False, 0.0, quiet=home)
            log_line("{} — сторож уходит, игра остаётся {}".format(
                "хозяин дома" if home else "окно закрылось",
                "работать" if pid_alive(read_pid(args.pid_file)) else "лежать"))
            Path(args.own_pid).unlink(missing_ok=True)
            Path(args.own_heartbeat).unlink(missing_ok=True)
            return 0
        first = False
        if not args.dry_run:
            write_pulse(args.own_heartbeat)
        starts, offline_noted, pause_until = duties(
            args, log_line, starts, offline_noted, pause_until)
        if args.once:
            return 0
        time.sleep(args.interval)


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description="Сторож бота «Племена Руси»")
    parser.add_argument("--once", action="store_true", help="одна проверка и выход")
    parser.add_argument("--ensure", action="store_true",
                        help="страховка: игру поднять всегда, сторожа — только в окне")
    parser.add_argument("--dry-run", action="store_true",
                        help="только сказать, что делал бы")
    parser.add_argument("--trace", action="store_true",
                        help="оставить след пуска в logs/ops/task_runs.log")
    parser.add_argument("--trace-tag", default="задание",
                        help="имя задания в следе пуска: по нему видно, кто пускал")
    parser.add_argument("--interval", type=float, default=CHECK_INTERVAL_SEC,
                        help="пауза между проверками, с")
    parser.add_argument("--mem-limit", type=int, default=MEM_LIMIT_MB,
                        help="сколько МБ может есть игра; 0 — не следить "
                             "(перезапуск сразу при превышении, в любое время)")
    parser.add_argument("--stale", type=float, default=STALE_SEC,
                        help="пульс старше этого — игра зависла, с")
    parser.add_argument("--code-root", default=str(ROOT),
                        help="где искать модули игры: их содержимое сравнивается "
                             "со слепком старта игры")
    parser.add_argument("--code-stamp", default=str(BOT_CODE_PATH),
                        help="слепок кода со старта игры (пишет сама игра)")
    parser.add_argument("--code-settle", type=float, default=CODE_SETTLE_SEC,
                        help="сколько секунд код должен не меняться, чтобы правка "
                             "считалась улёгшейся, с; 0 — без ожидания")
    parser.add_argument("--no-code-check", action="store_true",
                        help="не перезапускать игру по свежему коду")
    parser.add_argument("--wait", type=float, default=START_WAIT_SEC,
                        help="сколько ждать подъёма игры, с")
    parser.add_argument("--window", default=DEFAULT_WINDOW,
                        help="рабочее окно сторожа по Москве, «08:00-17:00»")
    parser.add_argument("--no-window", action="store_true",
                        help="сторожить круглосуточно")
    parser.add_argument("--start-now", action="store_true", help="поднять игру сейчас")
    parser.add_argument("--restart-now", action="store_true",
                        help="перезапустить игру сейчас (для правок)")
    parser.add_argument("--stop-now", action="store_true",
                        help="погасить игру сейчас (для правок)")
    parser.add_argument("--hold", action="store_true",
                        help="идёт работа: игру не поднимать и не чинить")
    parser.add_argument("--home", action="store_true",
                        help="хозяин дома: сторож уходит даже в рабочем окне "
                             "(страховка лишь поднимает лежащую игру)")
    parser.add_argument("--work", action="store_true",
                        help="хозяин за работой: сторож возвращается")
    parser.add_argument("--release", action="store_true",
                        help="работа закончена: снова стеречь игру")
    parser.add_argument("--launch", default=None, help="команда запуска игры")
    parser.add_argument("--pid-file", default=str(BOT_PID_PATH))
    parser.add_argument("--launch-lock", default=str(LAUNCH_LOCK_PATH),
                        help="замок запуска: второй сторож ждёт, а не плодит копию")
    parser.add_argument("--heartbeat", default=str(BOT_HEARTBEAT_PATH))
    parser.add_argument("--vk-pulse", default=str(BOT_VK_PATH))
    parser.add_argument("--stop-flag", default=str(BOT_STOP_FLAG))
    parser.add_argument("--hold-flag", default=str(BOT_HOLD_FLAG))
    parser.add_argument("--home-flag", default=str(BOT_HOME_FLAG))
    parser.add_argument("--own-pid", default=str(WATCHDOG_PID_PATH))
    parser.add_argument("--own-heartbeat", default=str(WATCHDOG_HEARTBEAT_PATH))
    parser.add_argument("--log", default=str(WATCHDOG_LOG_PATH))
    args = parser.parse_args(argv)
    args.code_check = not args.no_code_check
    if args.launch is None:
        args.launch = [pythonw(), "-u", "main.py"]
    return args


def main(argv=None) -> int:
    args = parse_args(argv)
    try:
        return watch(args)
    except KeyboardInterrupt:
        Logger(args.log)("сторож остановлен вручную")
        return 0


if __name__ == "__main__":
    sys.exit(main())
