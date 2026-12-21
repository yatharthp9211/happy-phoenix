@echo off
title PHOENIX v2 - Live Rigged Companion Demo (0 Models / Safe on Battery)
cd /d "%~dp0.."
if exist ".\phoenix_v2\.venv\Scripts\python.exe" (
    ".\phoenix_v2\.venv\Scripts\python.exe" -m phoenix_v2.main --ui-demo
) else (
    python -m phoenix_v2.main --ui-demo
)
pause
