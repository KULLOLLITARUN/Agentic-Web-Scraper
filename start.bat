@echo off
title Markpull - Launcher
color 0E

echo ==========================================================
echo    MARKPULL // AI WEB SCRAPER
echo ==========================================================
echo.

cd /d "%~dp0"

:: 1. Clear foreign virtual environment inherited from other projects
set VIRTUAL_ENV=
set PYTHONHOME=

:: Settings (environment variables, all optional):
::   MARKPULL_PORT    backend port, default 8001
::   MARKPULL_PYTHON  full path of the python.exe that has the requirements installed
set "PORT=8001"
if defined MARKPULL_PORT set "PORT=%MARKPULL_PORT%"
:: Running on your own machine: private addresses (a page on this PC) may be scraped.
:: A hosted server leaves this unset, and then they are refused.
if not defined MARKPULL_ALLOW_PRIVATE set "MARKPULL_ALLOW_PRIVATE=1"
set "VITE_BACKEND_URL=http://localhost:%PORT%"

:: 2. Find Python: MARKPULL_PYTHON, then the project's .venv, then the usual
:: per-user Python 3.12 install, then the py launcher.
set "PYTHON_EXE="
if defined MARKPULL_PYTHON if exist "%MARKPULL_PYTHON%" set "PYTHON_EXE=%MARKPULL_PYTHON%"
if not defined PYTHON_EXE if exist "%~dp0.venv\Scripts\python.exe" set "PYTHON_EXE=%~dp0.venv\Scripts\python.exe"
if not defined PYTHON_EXE if exist "%LOCALAPPDATA%\Programs\Python\Python312\python.exe" set "PYTHON_EXE=%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
set "PYTHON_CMD=py -3.12"
if defined PYTHON_EXE set PYTHON_CMD="%PYTHON_EXE%"

echo [1/2] Starting FastAPI Backend on http://127.0.0.1:%PORT%...
start "Markpull - Backend API" cmd /k "color 0A && title Markpull Backend (%PORT%) && %PYTHON_CMD% -m uvicorn api.main:app --host 127.0.0.1 --port %PORT%"

echo [2/2] Starting Vite React UI on http://localhost:5173...
cd /d "%~dp0frontend"
start "Markpull - App" cmd /k "color 0B && title Markpull App (5173) && npm run dev"

echo.
echo Waiting for both servers, then opening the browser...
powershell -NoProfile -Command "$d=(Get-Date).AddSeconds(60); foreach($u in 'http://127.0.0.1:%PORT%/health','http://localhost:5173/'){ while((Get-Date) -lt $d){ try{ Invoke-WebRequest $u -UseBasicParsing -TimeoutSec 1 | Out-Null; break }catch{ Start-Sleep -Milliseconds 150 } } }"
start http://localhost:5173

echo.
echo ==========================================================
echo [SUCCESS] Both services launched in separate windows!
echo - App:          http://localhost:5173
echo - API Docs:     http://localhost:%PORT%/docs
echo ==========================================================
echo.
pause