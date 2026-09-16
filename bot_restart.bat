@echo off
rem NOTE: keep this file ASCII-only - cmd.exe reads batch files in the
rem OEM codepage, and Cyrillic inside commands breaks them.
rem
rem Restart the game only - after edits. The watchdog, the schedule and anything
rem else are not touched: the game is stopped nicely (flag logs\ops\bot.stop) and
rem raised again under pythonw.
cd /d "%~dp0"
python scripts\watchdog.py --restart-now
pause
