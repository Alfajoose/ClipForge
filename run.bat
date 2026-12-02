@echo off
rem Runs ClipForge from source (first run sets up a private Python environment).
cd /d "%~dp0"
where python >nul 2>nul || (
  echo Python 3.10 or newer is required. Get it from https://www.python.org/downloads/
  echo Tick "Add python.exe to PATH" during install, then run this again.
  pause & exit /b 1
)
if not exist .venv\Scripts\python.exe (
  echo Setting up for first run...
  python -m venv .venv || (pause & exit /b 1)
  .venv\Scripts\python -m pip install --upgrade pip
  .venv\Scripts\python -m pip install -r requirements.txt || (pause & exit /b 1)
)
start "" .venv\Scripts\pythonw.exe clipforge.py %*
