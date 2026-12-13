@echo off
setlocal
cd /d "%~dp0"
if "%~1"=="" (
  python -X utf8 -B serve.py --open-series
) else (
  python -X utf8 -B series.py --open %*
)
if errorlevel 1 pause
