@echo off
setlocal EnableExtensions
chcp 65001 >nul
cd /d "%~dp0"
title NOZVI Studio

:: One window for the whole app: setup\launch.ps1 starts every service hidden (logs in logs\),
:: opens the browser and stops them all when this window closes. --check only reports.
set "LAUNCH_ARGS="
if /I "%~1"=="--check" set "LAUNCH_ARGS=-Check"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0setup\launch.ps1" %LAUNCH_ARGS%
set "LAUNCH_EXIT=%ERRORLEVEL%"
if not "%LAUNCH_EXIT%"=="0" if /I not "%~1"=="--check" pause
endlocal & exit /b %LAUNCH_EXIT%
