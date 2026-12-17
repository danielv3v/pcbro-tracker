@echo off
setlocal
cd /d "%~dp0"
title PCbro Tracker

where python >nul 2>nul
if errorlevel 1 (
    echo [ERROR] Python is not installed or not in PATH.
    echo Install Python 3.11+ from https://www.python.org/downloads/
    pause
    exit /b 1
)

python -c "import cryptography, requests" >nul 2>nul
if errorlevel 1 (
    echo [setup] Installing required Python packages...
    python -m pip install -r requirements.txt
    if errorlevel 1 (
        echo [ERROR] Failed to install dependencies from requirements.txt.
        pause
        exit /b 1
    )
)

python scripts\serve.py %*
if errorlevel 1 (
    echo.
    echo [ERROR] PCbro Tracker exited with an error.
    pause
    exit /b 1
)
