from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parent.parent
LOG_DIR = ROOT / "logs"
LOG_DIR.mkdir(exist_ok=True)

log_file = (LOG_DIR / "console.log").open("a", encoding="utf-8")
try:
    process = subprocess.Popen(
        [sys.executable, "-u", "main.py"],
        cwd=ROOT,
        stdin=subprocess.DEVNULL,
        stdout=log_file,
        stderr=subprocess.STDOUT,
        creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0),
        close_fds=True,
    )
finally:
    log_file.close()
print(f"my_rpg launched; PID={process.pid}", flush=True)
