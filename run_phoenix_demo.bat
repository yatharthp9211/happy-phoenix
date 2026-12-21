@echo off
cd /d "%~dp0"
set HF_HUB_OFFLINE=1
".\phoenix_v2\.venv\Scripts\python.exe" -m phoenix_v2.main --ui-demo
pause
