@echo off
setlocal DisableDelayedExpansion
chcp 65001 >nul
if "%~1"=="" (
  echo Drag one trusted Python file onto this script to register it.
  pause
  exit /b 1
)
python -B -X utf8 "%~dp0fengbai.py" add "%~f1"
pause
