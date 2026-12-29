@echo off
setlocal enabledelayedexpansion
title MediSense AI - Two-Device Local Server

cd /d "%~dp0"

echo ================================================================
echo   MediSense AI - Intelligent Medication Dispenser (Local Demo)
echo ================================================================
echo.

where python >nul 2>nul
if errorlevel 1 (
    echo [ERROR] Python is not installed or not in PATH.
    echo Please install Python 3.10+ from https://python.org and try again.
    pause
    exit /b 1
)

set "PORT=8000"
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" -c "import fastapi, uvicorn, pydantic, httpx, websockets, qrcode" >nul 2>nul
    if not errorlevel 1 call ".venv\Scripts\activate.bat"
)
python -c "import fastapi, uvicorn, pydantic, httpx, websockets, qrcode" >nul 2>nul
if errorlevel 1 (
    echo [ERROR] Python packages are missing. See README.md for offline setup.
    pause
    exit /b 1
)

for /f "delims=" %%i in ('python -c "from config import get_local_ip; print(get_local_ip())"') do set LOCAL_IP=%%i

echo.
echo ================================================================
echo   STARTING SERVER
echo   MediSense AI - Two Device Demo
echo.
echo   Dispenser (Laptop):
echo     http://127.0.0.1:8000/device
echo.
echo   Caregiver Dashboard (Laptop):
echo     http://127.0.0.1:8000/dashboard
echo.
echo   Smartphone URL (Same Wi-Fi Hotspot):
echo     http://!LOCAL_IP!:8000/dashboard
echo.
echo   QR Code URL:
echo     http://127.0.0.1:8000/api/qr?target=dashboard
echo ================================================================
echo.

if not defined MEDISENSE_NO_BROWSER start "" /b python -c "import time,webbrowser; time.sleep(2); webbrowser.open('http://127.0.0.1:8000/device')"
python -m uvicorn app:app --host 0.0.0.0 --port 8000

endlocal
