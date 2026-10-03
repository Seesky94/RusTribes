# -*- coding: utf-8 -*-
"""Дозор по коду: в проекте нет поломок, которых не читают тесты.

Зачем отдельная проверка. Тесты проекта падают на поведении — на числах боя,
на текстах карточек, на записях в базе. А мимо них проходит то, что видно только
интерпретатору: опечатка в модуле, импорт в никуда после переноса кода, лишняя
строка в списке импортов. Раньше такое ловилось лишь при живом запуске — например,
когда у игрока не нажималась кнопка. Теперь это ловит `scripts/lint.py`, а этот
тест держит дозор при себе: гоняется и в полном прогоне, и в выборочном.

Проверки, по шагам:

1. по всему проекту нет ошибок дозора;
2. по всему проекту нет и заметок — лишние импорты и двойные имена наведены;
3. сам дозор умеет находить поломки: на подложном файле видит импорт в никуда,
   голый `except:` и изменяемое значение по умолчанию;
4. чистый файл дозор не трогает — иначе он был бы шумом, а не проверкой;
5. новых назидательных строк нет: помечено только то, что перечислено в
   `text_voice_audit.ALLOWED` с причиной, и список не протух.
"""
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from lint import ERROR, NOTE, format_report, project_files, run_lint  # noqa: E402
from text_voice_audit import new_findings, stale_allowed  # noqa: E402


def _write(path: Path, text: str) -> Path:
    path.write_text(text, encoding="utf-8")
    return path


def main() -> int:
    files = project_files()
    findings = run_lint()
    errors = [f for f in findings if f.level == ERROR]
    notes = [f for f in findings if f.level == NOTE]

    if errors:
        print("1. дозор по коду: ПРОВАЛ — ошибок {}".format(len(errors)))
        print(format_report(findings, len(files)))
        return 1
    print("1. дозор по коду: {} файлов, ошибок нет: OK".format(len(files)))

    if notes:
        print("2. дозор по коду: заметок {} — их стоит разобрать".format(len(notes)))
        print(format_report(findings, len(files)))
        return 1
    print("2. лишних импортов и двойных имён нет: OK")

    with tempfile.TemporaryDirectory(prefix="rpg_lint_") as tmpdir:
        broken = _write(Path(tmpdir) / "probe_broken.py", (
            "from game.units import NO_SUCH_UNIT\n"
            "\n"
            "\n"
            "def feed(items=[]):\n"
            "    try:\n"
            "        return items\n"
            "    except:\n"
            "        return None\n"
        ))
        found = run_lint([str(broken)])
        texts = " | ".join(f.text for f in found if f.level == ERROR)
        wanted = ("в game.units нет имени NO_SUCH_UNIT",
                  "голый except:",
                  "изменяемое значение по умолчанию")
        missed = [w for w in wanted if w not in texts]
        if missed:
            print("3. подложный файл: дозор не увидел — {}".format(", ".join(missed)))
            print(format_report(found, 1))
            return 1
        print("3. дозор видит импорт в никуда, голый except и умолчание-список: OK")

        clean = _write(Path(tmpdir) / "probe_clean.py", (
            "\"\"\"Файл без единой зацепки.\"\"\"\n"
            "import os\n"
            "\n"
            "\n"
            "def where() -> str:\n"
            "    return os.getcwd()\n"
        ))
        quiet = run_lint([str(clean)])
        if quiet:
            print("4. чистый файл: дозор нашёл лишнее — {}".format(quiet))
            return 1
        print("4. чистый файл дозор не трогает: OK")

    # Вычитка текстов держится на глазах, а на глазах она и разъезжается:
    # список из девятнадцати помеченных строк перечитывали каждый раз вручную.
    # Теперь сторож спрашивает прямо: помечено что-то, чего нет в ALLOWED?
    fresh = new_findings()
    if fresh:
        print("5. назидательные строки: новых {} — их надо переписать".format(len(fresh)))
        for rel, lineno, label, text in fresh:
            print("   {}:{} [{}]".format(rel, lineno, label))
            print("      {}".format(text))
        print("   Список известных — scripts/text_voice_audit.py, ALLOWED")
        return 1
    stale = stale_allowed()
    if stale:
        print("5. список ALLOWED протух: {} записей не нашли своего места".format(len(stale)))
        for rel, text in stale:
            print("   {}: {}".format(rel, text))
        print("   Убери их из ALLOWED — зачем держать мёртвое исключение.")
        return 1
    print("5. назидательных строк нет: все помеченные — из известных, список свеж: OK")

    print("Дозор по коду пройден.")
    return 0


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass
    sys.exit(main())
