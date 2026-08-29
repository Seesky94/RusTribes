import asyncio
import json
import os
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from dotenv import load_dotenv

load_dotenv()
TOKEN = os.environ["VK_TOKEN"]

sys.path.insert(0, str(Path(__file__).resolve().parent))
from main import kb_main


async def main():
    import db

    await db.init_db()
    vk_id = int(sys.argv[1])
    text = sys.argv[2] if len(sys.argv) > 2 else "🏰 Главное меню. Кнопки внизу чата:"
    params = urllib.parse.urlencode(
        {
            "peer_id": vk_id,
            "message": text,
            "keyboard": kb_main(),
            "random_id": int(time.time() * 1000),
            "access_token": TOKEN,
            "v": "5.199",
        }
    ).encode("utf-8")
    req = urllib.request.Request("https://api.vk.ru/method/messages.send", data=params)
    with urllib.request.urlopen(req, timeout=20) as resp:
        print(resp.read().decode("utf-8"))


asyncio.run(main())
