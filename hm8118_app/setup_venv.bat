@echo off
setlocal
cd /d "%~dp0"
echo === HM8118 app: creating virtual environment in .venv ===

set "PY="
rem Prefer Python versions that have ready-made matplotlib wheels
for %%V in (3.12 3.13 3.11 3.14) do (
    if not defined PY (
        py -%%V -c "import sys" >nul 2>&1 && set "PY=py -%%V"
    )
)
if not defined PY (
    py -3 -c "import sys" >nul 2>&1 && set "PY=py -3"
)
if not defined PY (
    python -c "import sys" >nul 2>&1 && set "PY=python"
)
if not defined PY (
    echo Python not found. Install Python 3.12 from python.org and run this file again.
    pause
    exit /b 1
)
echo Using: %PY%
%PY% -c "import sys; print(sys.version)"

if not exist ".venv\Scripts\python.exe" (
    %PY% -m venv .venv
    if errorlevel 1 goto :fail
)
".venv\Scripts\python.exe" -m pip install --upgrade pip
if errorlevel 1 goto :fail
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 goto :fail
".venv\Scripts\python.exe" -c "import serial, matplotlib, tkinter, openpyxl, pyvisa, sv_ttk; print('OK: pyserial', serial.VERSION, '| matplotlib', matplotlib.__version__)"
if errorlevel 1 goto :fail

echo.
echo Done. Start the program with run_app.bat
pause
exit /b 0

:fail
echo.
echo FAILED - see messages above. To start over delete the .venv folder.
pause
exit /b 1
