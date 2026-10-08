@echo off
cd /d "%~dp0"
".venv\Scripts\python.exe" -m unitool
if errorlevel 1 pause
