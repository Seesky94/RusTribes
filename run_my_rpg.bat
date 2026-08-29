@echo off
setlocal
cd /d "%~dp0"

rem NOTE: keep this file ASCII-only - cmd.exe reads batch files in the
rem OEM codepage, and Cyrillic inside commands breaks them.
rem The bot itself writes Russian fine (it runs as UTF-8).

echo ============================================
echo   my_rpg - snapshot and start bot
echo ============================================
echo.

echo [1/3] Making project snapshot (code + DB + .env)...
python scripts\backup_project.py
if errorlevel 1 (
    echo.
    echo [ERROR] Snapshot failed. Bot NOT started - see error above.
    pause
    exit /b 1
)
echo.

echo [2/3] Stopping old bot processes...
powershell -NoProfile -Command "Get-CimInstance Win32_Process -Filter \"Name='python.exe' or Name='pythonw.exe'\" | Where-Object { $_.CommandLine -like '*main.py*' } | ForEach-Object { Write-Host ('  killing PID ' + $_.ProcessId); Stop-Process -Id $_.ProcessId -Force }"
timeout /t 2 /nobreak >nul
echo.

echo [3/3] Starting bot in a separate window...
start "my_rpg bot" cmd /k "chcp 65001 >nul && set PYTHONIOENCODING=utf-8 && python main.py"
echo.
echo Bot started. Logs are in the bot's own window.
echo You can close this window.
echo.
pause
exit /b 0
