@echo off
cd /d "%~dp0"
if not exist .venv\Scripts\pythonw.exe (
  py -3 -m venv .venv || python -m venv .venv || goto :error
)
.venv\Scripts\python -m pip install -q -r requirements.txt || goto :error
start "" .venv\Scripts\pythonw.exe main.py %*
exit /b 0
:error
echo Could not set up Crate Rescue. It needs Python 3.11 or newer from python.org.
pause
