@echo off
cd /d "%~dp0"
set PY=python
py -3.12 -c "import tkinter, sys" >nul 2>&1 && set PY=py -3.12
%PY% -m pip install --quiet pyserial
%PY% -c "import matplotlib" >nul 2>&1 || %PY% -m pip install --quiet matplotlib
%PY% -c "import sv_ttk" >nul 2>&1 || %PY% -m pip install --quiet sv-ttk
%PY% honda_kline_gui.py %*
if errorlevel 1 pause
