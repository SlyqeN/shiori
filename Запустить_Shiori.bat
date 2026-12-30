@echo off
cd /d "%~dp0"
where py >nul 2>nul
if errorlevel 1 (
  set "PYTHON=python"
) else (
  set "PYTHON=py -3"
)
start "" http://127.0.0.1:8088
%PYTHON% app.py --host 127.0.0.1 --port 8088
pause
