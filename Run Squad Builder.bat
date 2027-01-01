@echo off
rem Starts Squad Builder without a console window. It ends when you close its own window.
cd /d "%~dp0"
where pyw >nul 2>nul
if not errorlevel 1 (
  start "" pyw -3 -m sblib
  exit /b
)
where pythonw >nul 2>nul
if not errorlevel 1 (
  start "" pythonw -m sblib
  exit /b
)
echo Squad Builder needs Python 3.12 or newer: https://www.python.org/downloads/
pause
