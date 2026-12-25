@echo off
rem Double-click to start the Integration Builder and open it in your browser.
cd /d "%~dp0"
where python >nul 2>nul
if %errorlevel%==0 (python -m app.server --open) else (py -3 -m app.server --open)
echo.
echo The server stopped. If Python was not found, install Python 3.11 or newer from python.org.
pause
