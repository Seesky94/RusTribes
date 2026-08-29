from pathlib import Path

text = Path('scripts/run_my_rpg.py').read_text(encoding='utf-8')
assert '[sys.executable, "-u", "main.py"]' in text
assert 'close_fds=True' in text
assert 'process.pid' in text
print('Launcher: OK')
