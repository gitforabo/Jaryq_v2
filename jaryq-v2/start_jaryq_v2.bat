@echo off
title Jaryq v2 Server (Port 8090)
cd /d "%~dp0backend"

set "PY_EXE=%~dp0backend\.venv\Scripts\python.exe"
if not exist "%PY_EXE%" set "PY_EXE=python"

:loop
echo [%date% %time%] Starting Jaryq v2 on http://0.0.0.0:8090 ...
"%PY_EXE%" -m uvicorn app.main:app --app-dir "%~dp0backend" --host 0.0.0.0 --port 8090
if "%1"=="--daemon" (
    echo [%date% %time%] Process exited with code %ERRORLEVEL%, restarting in 5 seconds...
    timeout /t 5 /nobreak >nul
    goto loop
)
pause
