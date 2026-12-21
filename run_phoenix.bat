@echo off
setlocal
cd /d "%~dp0"

:: Request Administrator privileges (UAC prompt) unless --no-admin is passed
:: so Windows UIA and notification watchers can inspect elevated/system windows.
if /I "%~1"=="--no-admin" (
    shift
    goto :run_phoenix
)
net session >nul 2>&1
if %errorlevel% neq 0 (
    echo [PHOENIX] Requesting Administrator privileges for full Windows UIA ^& Notification access...
    powershell -NoProfile -ExecutionPolicy Bypass -Command "Start-Process -FilePath '%~f0' -ArgumentList '%*' -Verb RunAs"
    exit /b 0
)

:run_phoenix
set HF_HUB_OFFLINE=1
".\phoenix_v2\.venv\Scripts\python.exe" -m phoenix_v2.main --ui %*
pause
