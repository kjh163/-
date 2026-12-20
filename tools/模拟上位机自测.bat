@echo off
setlocal
cd /d "%~dp0.." || exit /b 1
set "PYTHON=python"
if exist ".venv\Scripts\python.exe" set "PYTHON=.venv\Scripts\python.exe"
"%PYTHON%" tools\sim_devices.py --auto
set "rc=%errorlevel%"
if not "%rc%"=="0" pause
exit /b %rc%
