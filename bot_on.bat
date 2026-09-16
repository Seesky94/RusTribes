@echo off
rem NOTE: keep this file ASCII-only - cmd.exe reads batch files in the
rem OEM codepage, and Cyrillic inside commands breaks them.
rem
rem Work finished: release the hold flag and raise the game.
cd /d "%~dp0"
python scripts\watchdog.py --release
python scripts\watchdog.py --start-now
pause
