# -*- coding: utf-8 -*-
"""Живучесть бота: поллинг перезапускается сам, пульс стучит даже без сети.

Два утверждения, от которых зависит время простоя домашнего сервера:

1. Поллинг больше не заканчивает жизнь бота. Раньше `poll_loop` ждал runner один
   раз: любая ошибка, пробившая поллинг насквозь (порванная сеть в момент
   переподключения, ответ ВК не тем, чем надо), заканчивала `main()`, и бот молчал
   до ручного перезапуска.
2. Пульс для сторожа не зависит от ВК. Если бы `bot.heartbeat` писался только
   после успешного запроса к ВК, сторож во время отключённого интернета принимал
   бы живого бота за зависшего и устраивал бы перезапуск за перезапуском.
3. Обрывы самого опроса не теряются. VKBottle ловит их сам и переподключается
   молча, а пульс ходит на другой хост (api.vk.com против lp.vk.com), так что
   сбой связи был виден только в консоли: 39 строк за два дня, ноль в bot.log.
   Теперь серия сбоев считается и попадает в bot.log.
"""
import asyncio
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import main as M  # noqa: E402
import game.sweepers as S  # noqa: E402


class QuietLog:
    """Заглушка лога: ошибки в этом тесте ожидаемы и в bot.log им не место."""

    def __getattr__(self, name):
        return lambda *args, **kwargs: None


def check_poll_retries():
    """Упал — перезапустился; вернулся сам — тоже перезапустился."""
    attempts = []
    never = asyncio.Event()

    class FakeBot:
        def run_polling(self):
            attempts.append(len(attempts) + 1)
            if len(attempts) == 1:
                # Поллинг вернулся сам, не бросив ошибки.
                async def returned():
                    return None
                return returned()
            if len(attempts) == 2:
                raise ConnectionError("сеть отвалилась")
            # Третья попытка «работает» до отмены задачи.
            async def works():
                await never.wait()
            return works()

    old = (M.bot, M.log, M.POLL_RETRY_MIN_SEC, M.POLL_RETRY_MAX_SEC)
    M.bot, M.log = FakeBot(), QuietLog()
    M.POLL_RETRY_MIN_SEC, M.POLL_RETRY_MAX_SEC = 0.01, 0.05
    try:
        async def scenario():
            task = asyncio.create_task(M.poll_loop())
            deadline = time.time() + 10
            while len(attempts) < 3 and time.time() < deadline:
                await asyncio.sleep(0.02)
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
        asyncio.run(scenario())
    finally:
        M.bot, M.log, M.POLL_RETRY_MIN_SEC, M.POLL_RETRY_MAX_SEC = old
    assert len(attempts) >= 3, attempts
    print("1. Поллинг: ошибка и само-возврат ведут к перезапуску ({} попытки): OK".format(
        len(attempts)))


def check_heartbeat_without_vk():
    """Пульс «жив» идёт, даже когда ВК не отвечает; отметки «ВК отвечает» нет."""
    class DeadBot:
        class api:
            @staticmethod
            async def request(*args, **kwargs):
                raise ConnectionError("ВК недоступен")

    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        old = (S.bot, S.log, S.BOT_HEARTBEAT_PATH, S.BOT_VK_PATH,
               S.BOT_HEARTBEAT_SEC, S.BOT_VK_CHECK_SEC)
        notes = []
        S.bot = DeadBot()
        S.log = type("L", (), {
            "warning": lambda self, *a, **k: notes.append(a[0] % a[1:] if len(a) > 1 else a[0]),
        })()
        S.BOT_HEARTBEAT_PATH = tmp / "bot.heartbeat"
        S.BOT_VK_PATH = tmp / "bot.vk"
        S.BOT_HEARTBEAT_SEC = 0.02
        S.BOT_VK_CHECK_SEC = 0.0
        try:
            async def scenario():
                task = asyncio.create_task(S.heartbeat_sweeper())
                deadline = time.time() + 5
                while not S.BOT_VK_PATH.exists() and time.time() < deadline:
                    await asyncio.sleep(0.02)
                await asyncio.sleep(0.2)
                task.cancel()
                try:
                    await task
                except asyncio.CancelledError:
                    pass
            asyncio.run(scenario())
            assert S.BOT_HEARTBEAT_PATH.exists(), "пульса нет — сторож счёл бы бота мёртвым"
            assert not S.BOT_VK_PATH.exists(), "отметка ВК при мёртвой сети не должна появляться"
            assert any("ВК не отвечает" in note for note in notes), notes
        finally:
            (S.bot, S.log, S.BOT_HEARTBEAT_PATH, S.BOT_VK_PATH,
             S.BOT_HEARTBEAT_SEC, S.BOT_VK_CHECK_SEC) = old
    print("2. Пульс: «жив» стучит при мёртвой сети, ложной отметки ВК нет: OK")


def check_vk_poll_counter():
    """Сбои опроса ВК, которые VKBottle глотает сам, попадают в bot.log."""
    import logging
    import runtime

    notes = []

    class Collect:
        def __getattr__(self, _name):
            return lambda fmt, *a: notes.append(fmt % a if a else fmt)

    counter = runtime.install_vk_poll_counter()
    old_log = runtime.log
    runtime.log = Collect()
    vk_logger = logging.getLogger("vkbottle")
    try:
        counter.streak = 0
        counter._first_at = 0.0
        counter._last_at = 0.0

        def fail(times, text="Unable to make request to BotPolling, retrying..."):
            for _ in range(times):
                vk_logger.error(text)

        # Пара сбоев — обычное дело, молчим.
        fail(runtime.VK_POLL_FAIL_WARN - 1)
        assert counter.streak == runtime.VK_POLL_FAIL_WARN - 1, counter.streak
        assert not notes, notes
        assert runtime.vk_poll_failures() == counter.streak

        # Пятый — уже сбой связи, а не моргание: об этом должна быть строка.
        fail(1)
        assert any("сбоев подряд" in n for n in notes), notes

        # Чужое сообщение того же логгера счётчиком не считается.
        before = counter.streak
        vk_logger.error("какая-то другая ошибка vkbottle")
        assert counter.streak == before, counter.streak

        # Тишина длиннее порога означает, что связь вернулась: следующий сбой
        # начинает новую серию и сначала говорит, что связь была.
        notes.clear()
        counter._last_at = time.time() - runtime.VK_POLL_RECOVER_SEC - 1
        fail(1)
        assert any("связь вернулась" in n for n in notes), notes
        assert counter.streak == 1, counter.streak
    finally:
        runtime.log = old_log
        vk_logger.removeHandler(counter)

    # Счётчик заведён в бота: иначе о нём никто не узнает.
    main_text = Path("main.py").read_text(encoding="utf-8")
    assert "install_vk_poll_counter()" in main_text, main_text
    print("3. Счётчик сбоев опроса ВК: пишет в bot.log и считает серию: OK")


def check_stop_flag():
    """Флаг от сторожа сворачивает игру; без флага игра не выходит сама."""
    import runtime
    old_flag, old_pause = runtime.BOT_STOP_FLAG, M.STOP_CHECK_SEC
    with tempfile.TemporaryDirectory() as tmp:
        flag = Path(tmp) / "bot.stop"
        runtime.BOT_STOP_FLAG = flag
        M.STOP_CHECK_SEC = 0.05          # чтобы тест не ждал настоящие пять секунд
        try:
            async def scenario():
                task = asyncio.create_task(M.stop_watcher())
                await asyncio.sleep(0.1)
                assert not task.done(), "без флага сворачиваться нечего"
                flag.write_text("1", encoding="ascii")
                await asyncio.wait_for(task, timeout=10)
            asyncio.run(scenario())
            # Флаг остался от грубого падения: новый запуск его снимает сам,
            # иначе выключился бы на первой же проверке.
            flag.write_text("1", encoding="ascii")
            M.BOT_STOP_FLAG = flag
            M.log = QuietLog()
            M.clear_stale_stop_flag()
            assert not flag.exists(), "старый флаг должен быть снят"
        finally:
            runtime.BOT_STOP_FLAG, M.STOP_CHECK_SEC = old_flag, old_pause
    print("4. Флаг сторожа: игра сворачивается сама, старый флаг снимается: OK")


def check_wiring():
    """Пульс и сторож заведены в бота и в запуск — по тексту, как test_runtime_tasks."""
    main_text = Path("main.py").read_text(encoding="utf-8")
    assert "heartbeat_sweeper" in main_text, "пульс не запускается вместе с ботом"
    assert "check_project_modules()" in main_text
    assert "POLL_RETRY_MIN_SEC" in main_text and "поллинг упал" in main_text
    assert "stop_watcher()" in main_text and "clear_stale_stop_flag()" in main_text
    # Пути пульса — из runtime, а не свои копии: игра и сторож должны смотреть на
    # одни и те же файлы.
    sweepers_text = Path("game/sweepers.py").read_text(encoding="utf-8")
    assert "from runtime import" in sweepers_text
    assert "BOT_HEARTBEAT_PATH" in sweepers_text and "BOT_VK_PATH" in sweepers_text
    installer = Path("scripts/install_autostart.py").read_text(encoding="utf-8")
    assert "Startup" in installer or "Автозагрузка" in installer
    print("5. Проводка: пульс в задачах бота, ретраи поллинга, автозагрузка: OK")


def main() -> int:
    check_poll_retries()
    check_heartbeat_without_vk()
    check_vk_poll_counter()
    check_stop_flag()
    check_wiring()
    print("Живучесть бота: все проверки пройдены. OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
