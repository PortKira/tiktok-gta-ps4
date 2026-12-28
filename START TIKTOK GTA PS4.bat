@echo off
cd /d "%~dp0"
net session >nul 2>&1
if not %errorlevel%==0 (
    powershell -NoProfile -Command "Start-Process -FilePath '%~f0' -Verb RunAs"
    exit /b
)
set "PY=%LOCALAPPDATA%\Programs\Python\Python310\pythonw.exe"
if not exist "%PY%" set "PY=%LOCALAPPDATA%\Programs\Python\Python310\python.exe"
if not exist "%PY%" set "PY=pythonw.exe"
start "" "%PY%" "%~dp0app.py"
