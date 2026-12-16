@echo off
chcp 65001 >nul
setlocal

REM Script chay 1-click tren Windows (Asus / VAIO)
REM Tu dong nap .env (neu co), tao Dashboard HTML va mo tren trinh duyet (--open).
REM Co the truyen them tham so: run_local.bat --send-email  hoac  run_local.bat --thinking-level low

cd /d "%~dp0"

if exist ".venv\Scripts\python.exe" (
    set "PYTHON_BIN=.venv\Scripts\python.exe"
) else (
    set "PYTHON_BIN=python"
)

"%PYTHON_BIN%" "%~dp0combined_crawler.py" --hours 24 --output-dir "%~dp0reports" --open %*

if errorlevel 1 (
    echo.
    echo [!] Co loi xay ra trong qua trinh chay.
    pause
    exit /b 1
)

echo.
echo [OK] Hoan tat! File co dinh: %~dp0reports\latest_dashboard.html
endlocal
