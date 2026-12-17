@echo off
rem Starts Edison on Windows, once installer.bat has been run.
chcp 65001 > nul
cd /d "%~dp0"

if not exist venv\Scripts\python.exe (
    echo Edison n'est pas encore installé. Double-cliquez d'abord sur installer.bat
    pause
    exit /b 1
)
venv\Scripts\python.exe -m edison || pause
