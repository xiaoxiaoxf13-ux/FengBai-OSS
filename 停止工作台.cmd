@echo off
setlocal
chcp 65001 >nul
python -B -X utf8 "%~dp0fengbai.py" stop
if errorlevel 1 (
  pause
  exit /b 1
)
