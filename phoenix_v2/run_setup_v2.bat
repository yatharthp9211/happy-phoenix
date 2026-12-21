@echo off
title PHOENIX v2 - Full Dependency & Model Downloader
cd /d "%~dp0.."
powershell -NoExit -ExecutionPolicy Bypass -File ".\phoenix_v2\setup_phoenix_v2.ps1" -Brain twil
