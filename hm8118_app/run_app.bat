@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    call setup_venv.bat
    if not exist ".venv\Scripts\python.exe" exit /b 1
)
".venv\Scripts\python.exe" hm8118_app.py
if errorlevel 1 pause
