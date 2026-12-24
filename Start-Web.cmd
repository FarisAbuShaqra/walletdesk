@echo off
setlocal DisableDelayedExpansion
cd /d "%SystemRoot%\System32" || exit /b 1
set "desk=%~dp0"
set "runtime=%desk%.wd-runtime"
set "python=%runtime%\Scripts\python.exe"
if not exist "%python%" (
  py.exe -3.12 -I -B -m venv "%runtime%" || goto fail
)
fc.exe /b "%desk%requirements.lock" "%runtime%\installed.lock" >nul 2>&1
if errorlevel 1 (
  "%python%" -I -B -m pip install --disable-pip-version-check --only-binary=:all: --require-hashes -r "%desk%requirements.lock" || goto fail
  copy /y "%desk%requirements.lock" "%runtime%\installed.lock" >nul || goto fail
)
rem Check before replacing assets that might be in use by another instance.
"%python%" -I -B "%desk%web_server.py" --check-port || goto fail
fc.exe /b "%desk%web\package-lock.json" "%desk%web\node_modules\.walletdesk.lock" >nul 2>&1
if errorlevel 1 (
  call npm.cmd --prefix "%desk%web" ci --ignore-scripts --no-fund --no-audit || goto fail
  copy /y "%desk%web\package-lock.json" "%desk%web\node_modules\.walletdesk.lock" >nul || goto fail
)
call npm.cmd --prefix "%desk%web" run build || goto fail
echo Keep this window open. Press Ctrl+C to stop WalletDesk.
"%python%" -I -B "%desk%web_server.py"
if errorlevel 1 goto fail
exit /b 0
:fail
echo WalletDesk could not start. Check Python 3.12 x64, Node.js and port 3004.
pause
exit /b 1
