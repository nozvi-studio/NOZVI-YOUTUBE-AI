@echo off
setlocal EnableExtensions
chcp 65001 >nul
cd /d "%~dp0"

:: One-click setup for a fresh Windows machine: installs everything, then starts NOZVI Studio.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0setup\install.ps1" %*
set "SETUP_EXIT=%ERRORLEVEL%"
if "%SETUP_EXIT%"=="2" (
    echo.
    pause
    endlocal
    exit /b 2
)
if not "%SETUP_EXIT%"=="0" (
    echo.
    echo Cai dat that bai. Doc thong bao loi o tren, sua roi bam dup lai setup-nozvi.bat.
    pause
    endlocal
    exit /b 1
)

echo.
echo Dang khoi dong NOZVI Studio...
call "%~dp0start-nozvi.bat"
endlocal
