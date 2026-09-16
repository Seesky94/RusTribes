@echo off
rem NOTE: keep this file ASCII-only - cmd.exe reads batch files in the OEM codepage.
rem
rem Run this AS ADMINISTRATOR (right click -> Run as administrator).
rem
rem It puts the Windows tasks in place: "at logon" (game up seconds after boot) and
rem the five-minute safety net. No password is asked: both run only while the user is
rem logged on, and the machine logs itself in (see install_autologon.py).
rem
rem If autologon is off, the same window shows it at the end - then either enable it:
rem     python scripts\install_autologon.py --install --blank-password --logon-task
rem or keep typing the password after a reboot.
cd /d "%~dp0"
python scripts\install_tasks.py --install --logged-on
echo.
python scripts\install_autologon.py --status
pause
