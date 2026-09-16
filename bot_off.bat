@echo off
rem NOTE: keep this file ASCII-only - cmd.exe reads batch files in the
rem OEM codepage, and Cyrillic inside commands breaks them.
rem
rem Going to work on the project: hold the game (nobody will raise it behind our
rem back, not even the five-minute tick) and stop it nicely.
cd /d "%~dp0"
python scripts\watchdog.py --hold
python scripts\watchdog.py --stop-now
pause
