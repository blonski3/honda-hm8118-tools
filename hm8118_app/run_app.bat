@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    call setup_venv.bat
    if not exist ".venv\Scripts\python.exe" exit /b 1
)
rem packages added in v0.12 / v0.13: update an older .venv
".venv\Scripts\python.exe" -c "import openpyxl, pyvisa, sv_ttk" >nul 2>&1
if errorlevel 1 call setup_venv.bat
".venv\Scripts\python.exe" hm8118_app.py
if errorlevel 1 pause
