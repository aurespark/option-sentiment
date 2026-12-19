@echo off
setlocal
cd /d "%~dp0"
title Option Sentiment System
set "URL=http://127.0.0.1:8000/"

rem Already running? Just open the page. A second copy would subscribe
rem every DDE item again and can exhaust XQ's subscription limit.
curl.exe -fs -o nul --max-time 2 "%URL%api/snapshot"
if errorlevel 1 goto :setup
echo Already running. Opening %URL%
start "" "%URL%"
echo If the browser did not open, go to %URL% yourself.
pause
exit /b 0

:setup
rem First run: create the venv and install Python packages.
if exist ".venv\Scripts\python.exe" goto :venv_ok
echo First run: creating .venv ...
where py >nul 2>nul
if errorlevel 1 goto :venv_python
py -3 -m venv .venv
goto :venv_created
:venv_python
python -m venv .venv
:venv_created
if errorlevel 1 goto :fail
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 goto :fail
:venv_ok
rem Packages added after the venv was created (e.g. pywinauto for XQ auto-login).
".venv\Scripts\python.exe" -c "import pywinauto" 2>nul || ".venv\Scripts\python.exe" -m pip install -r requirements.txt

rem Build the web UI on first run, and again when the frontend sources
rem are newer than the last build (e.g. after git pull).
powershell -NoProfile -Command "if (-not (Test-Path 'web\dist\index.html')) { exit 1 }; $src = (Get-ChildItem 'web\src','web\index.html','web\package.json' -Recurse -File | Measure-Object LastWriteTime -Maximum).Maximum; if ($src -gt (Get-Item 'web\dist\index.html').LastWriteTime) { exit 1 }"
if not errorlevel 1 goto :web_ok
echo Building web UI ...
where npm >nul 2>nul
if not errorlevel 1 goto :web_build
echo Node.js / npm not found. Install Node.js, then run start.bat again.
goto :fail
:web_build
pushd web
call npm ci
if errorlevel 1 goto :web_fail
call npm run build
if errorlevel 1 goto :web_fail
popd
goto :web_ok
:web_fail
popd
goto :fail
:web_ok

echo.
rem Open and log in to XQ if needed, then wait until DDE returns a quote.
".venv\Scripts\python.exe" xq_start.py
if not errorlevel 1 goto :xq_ok
echo.
echo XQ / DDE is not ready (see the message above).
echo Close this window to stop, or press any key to start anyway.
pause
:xq_ok

echo.
echo Starting %URL% - the browser opens once the server is ready.
echo Stop with Ctrl+C here, or the stop button on the Settings page.
echo Do NOT force-close this window or kill python.exe: XQ may keep
echo the DDE subscriptions and then refuse every new one.
echo.

rem Open the browser once the API answers (up to about 60 seconds).
start /b cmd /c "for /l %%i in (1,1,60) do ((curl.exe -fs -o nul --max-time 2 %URL%api/snapshot && start %URL% && exit /b) & ping -n 2 127.0.0.1 >nul)"

".venv\Scripts\python.exe" api.py
set "RC=%errorlevel%"
echo.
echo Server stopped (exit code %RC%).
pause
exit /b %RC%

:fail
echo.
echo Setup failed. Fix the error above, then run start.bat again.
pause
exit /b 1
