@echo off
setlocal EnableExtensions
chcp 65001 >nul

cd /d "%~dp0"
set "ROOT_DIR=%CD%"
set "CHECK_ONLY=0"
if exist ".runtime\node\node.exe" set "PATH=%ROOT_DIR%\.runtime\node;%PATH%"
if /I "%~1"=="--check" set "CHECK_ONLY=1"

echo ============================================================
echo   NOZVI Studio - Khoi dong he thong cuc bo (Local Dev)
echo   Thu muc du an: %ROOT_DIR%
echo ============================================================
echo.

:: 1. Kiem tra dieu kien tien quyet
if not exist ".venv\Scripts\python.exe" (
    echo [LOI] Khong tim thay .venv\Scripts\python.exe
    echo       May moi: bam dup setup-nozvi.bat de cai dat tu dong.
    goto :fail
)

if not exist "node_modules\.bin\vite.cmd" (
    echo [LOI] Khong tim thay node_modules\.bin\vite.cmd
    echo       May moi: bam dup setup-nozvi.bat de cai dat tu dong.
    goto :fail
)

where npm.cmd >nul 2>&1
if errorlevel 1 (
    echo [LOI] Khong tim thay npm.cmd. Bam dup setup-nozvi.bat de cai Node.js tu dong.
    goto :fail
)

if not exist ".env" (
    echo [LOI] Khong tim thay file .env tai thu muc goc du an.
    echo       Xin file .env tu quan tri vien va chep vao thu muc nay. Xem SETUP.md.
    goto :fail
)

:: 2. Khoi dong Backend API (FastAPI - cong 8000)
set "STARTED_BACKEND=0"
call :is_port_listening 8000
if errorlevel 1 (
    if "%CHECK_ONLY%"=="1" (
        echo [CHECK] Backend API ^(8000^): cong dang trong, san sang khoi dong.
    ) else (
        echo [KHOI DONG] Backend API ^(http://127.0.0.1:8000^)...
        start "NOZVI - Backend API (8000)" /D "%ROOT_DIR%" cmd /k ".venv\Scripts\python.exe -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000 --reload --reload-dir backend/app"
        set "STARTED_BACKEND=1"
    )
) else (
    echo [BO QUA] Cong 8000 dang co tien trinh lang nghe ^(Backend API hoac dich vu khac da chay^).
)

if "%STARTED_BACKEND%"=="1" (
    echo          Dang cho 2 giay de Backend san sang nhan SSE noi bo...
    timeout /t 2 /nobreak >nul
)

:: 3. Khoi dong Media Worker (backend.app.worker)
call :is_worker_running
if errorlevel 1 (
    if "%CHECK_ONLY%"=="1" (
        echo [CHECK] Media Worker: chua chay, san sang khoi dong.
    ) else (
        echo [KHOI DONG] Media Worker ^(backend.app.worker^)...
        start "NOZVI - Media Worker" /D "%ROOT_DIR%" cmd /k ".venv\Scripts\python.exe -u -m backend.app.worker"
    )
) else (
    echo [BO QUA] Media Worker ^(backend.app.worker^) dang chay san.
)

:: 4. Khoi dong OmniVoice GPU HTTP Server (cong 8880) neu da cai omnivoice
".venv\Scripts\python.exe" -c "import importlib.util, sys; sys.exit(0 if importlib.util.find_spec('omnivoice') else 1)" >nul 2>&1
if errorlevel 1 (
    echo [THONG TIN] Goi omnivoice chua duoc cai trong .venv - bo qua OmniVoice Server.
) else (
    call :is_port_listening 8880
    if errorlevel 1 (
        if "%CHECK_ONLY%"=="1" (
            echo [CHECK] OmniVoice Server ^(8880^): cong dang trong, san sang khoi dong.
        ) else (
            echo [KHOI DONG] OmniVoice Server ^(http://127.0.0.1:8880, --preload^)...
            start "NOZVI - OmniVoice Server (8880)" /D "%ROOT_DIR%" cmd /k ".venv\Scripts\python.exe -u scripts\omnivoice_server.py --host 127.0.0.1 --port 8880 --preload"
        )
    ) else (
        echo [BO QUA] Cong 8880 dang co tien trinh lang nghe ^(OmniVoice Server da chay^).
    )
)

:: 5. Khoi dong Audio 3-Stem Sidecar (cong 8882) neu .env co bat AUDIO_SEP3_API_URL
set "SEP3_PY=.venv\Scripts\python.exe"
if exist ".venv-gpu-audio\Scripts\python.exe" set "SEP3_PY=.venv-gpu-audio\Scripts\python.exe"
findstr /R /C:"^AUDIO_SEP3_API_URL=..*" ".env" >nul 2>&1
if not errorlevel 1 (
    call :is_port_listening 8882
    if errorlevel 1 (
        if "%CHECK_ONLY%"=="1" (
            echo [CHECK] Audio 3-Stem Sidecar ^(8882^): duoc bat trong .env, san sang khoi dong.
        ) else (
            echo [KHOI DONG] Audio 3-Stem Sidecar ^(http://127.0.0.1:8882^)...
            start "NOZVI - Audio 3-Stem (8882)" /D "%ROOT_DIR%" cmd /k "%SEP3_PY% -m uvicorn scripts.audio_sep3_server:app --host 127.0.0.1 --port 8882"
        )
    ) else (
        echo [BO QUA] Cong 8882 dang co tien trinh lang nghe ^(Audio 3-Stem Sidecar da chay^).
    )
)

:: 6. Khoi dong Frontend Vite Dev Server (cong 5173)
call :is_port_listening 5173
if errorlevel 1 (
    if "%CHECK_ONLY%"=="1" (
        echo [CHECK] Frontend Vite ^(5173^): cong dang trong, san sang khoi dong.
    ) else (
        echo [KHOI DONG] Frontend Vite ^(http://localhost:5173^)...
        start "NOZVI - Frontend Vite (5173)" /D "%ROOT_DIR%" cmd /k "npm.cmd run dev"
    )
) else (
    echo [BO QUA] Cong 5173 dang co tien trinh lang nghe ^(Frontend Vite da chay^).
)

echo.
echo ============================================================
echo   HOAN TAT KHOI DONG NOZVI STUDIO
echo   - Giao dien Local : http://localhost:5173/
echo   - Giao dien Domain: http://yt.nozvi.com:5173/
echo   - Backend API Docs: http://127.0.0.1:8000/api/v1/docs
echo   - OmniVoice Health: http://127.0.0.1:8880/health
echo ============================================================
echo.
if "%CHECK_ONLY%"=="0" (
    echo Cua so nay co the dong. Cac dich vu dang chay trong tung cua so rieng.
    pause
)
endlocal
exit /b 0

:is_port_listening
set "_PORT=%~1"
netstat -ano -p tcp | findstr /R /C:":%_PORT% .*LISTENING" >nul 2>&1
if errorlevel 1 exit /b 1
exit /b 0

:is_worker_running
powershell -NoProfile -Command "if (Get-CimInstance Win32_Process | Where-Object { $_.Name -like 'python*' -and $_.CommandLine -like '*backend.app.worker*' }) { exit 0 } else { exit 1 }" >nul 2>&1
if errorlevel 1 exit /b 1
exit /b 0

:fail
echo.
echo Khoi dong that bai. Kiem tra thong bao loi o tren.
if "%CHECK_ONLY%"=="0" pause
endlocal
exit /b 1
