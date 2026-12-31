@echo off
setlocal
chcp 65001 >nul
if defined FENGBAI_NO_BROWSER (
  python -B -X utf8 "%~dp0fengbai.py" start
) else (
  python -B -X utf8 "%~dp0fengbai.py" start --open
)
if errorlevel 1 (
  echo Check Python 3.10+ and the service log.
  pause
  exit /b 1
)
