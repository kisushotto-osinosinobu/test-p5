@echo off
cd /d "%~dp0"
if exist "FtbP5X-MAA.exe" (
  start "" "FtbP5X-MAA.exe"
  exit /b 0
)
if not exist ".venv\Scripts\pythonw.exe" (
  echo Please run setup_gui.ps1 first.
  pause
  exit /b 1
)
start "" ".venv\Scripts\pythonw.exe" "desktop.py"
