@echo off
setlocal DisableDelayedExpansion
cd /d "%SystemRoot%\System32" || exit /b 1
set "mode="
if not "%~2"=="" goto usage
if /i "%~1"=="--demo" set "mode=--demo"
if not "%~1"=="" if not defined mode goto usage
where py.exe >nul 2>&1
if errorlevel 1 goto fallback
py.exe -3 -I -S -B "%~dp0grid.py" %mode%
if errorlevel 1 pause
exit /b
:fallback
python.exe -I -S -B "%~dp0grid.py" %mode%
if errorlevel 1 pause
exit /b
:usage
echo Usage: Start.cmd [--demo]
exit /b 2
