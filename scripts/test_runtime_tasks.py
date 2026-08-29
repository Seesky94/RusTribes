from pathlib import Path

text = Path('main.py').read_text(encoding='utf-8')
assert 'asyncio.create_task(worker(), name=worker.__name__)' in text
assert 'task.cancel()' in text
assert 'bot.loop_wrapper.add_task' not in text
print('Управление фоновыми задачами: OK')
