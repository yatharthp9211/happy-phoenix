@echo off
setlocal
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0restart_phoenix.ps1" %*
