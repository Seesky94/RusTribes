@echo off
setlocal
cd /d "%~dp0"

rem NOTE: keep this file ASCII-only - cmd.exe reads batch files in the
rem OEM codepage, and Cyrillic inside commands breaks them.
rem chcp 65001 + PYTHONUTF8 give the tests a real UTF-8 console, so the
rem arrows and emoji in their output no longer kill an otherwise passing run.

chcp 65001 >nul
set PYTHONUTF8=1
set PYTHONIOENCODING=utf-8

echo ============================================
echo   my_rpg - run all tests
echo ============================================
echo.
echo Optional filter, e.g.:  run_tests.bat battle
echo.

python scripts\run_all_tests.py %*
set CODE=%ERRORLEVEL%
echo.
if not "%CODE%"=="0" (
    echo [FAIL] Some tests failed - see above.
) else (
    echo [OK] All tests passed.
)
pause
exit /b %CODE%
