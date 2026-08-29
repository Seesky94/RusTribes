import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import main


def main_test():
    assert main.norm("🏠 Главная!") == "главная"
    assert main.norm("  Текущие   дела  ") == "текущие дела"

    main._processed_event_ids.clear()
    assert main.remember_event("event-1") is True
    assert main.remember_event("event-1") is False
    assert main.remember_event("event-2") is True
    print("1. нормализация команд: ок")
    print("2. дедупликация VK-событий: ок")


if __name__ == "__main__":
    main_test()
