@echo off
setlocal EnableDelayedExpansion
cd /d "%~dp0"
echo.
echo   Holocron - mpv WebUI control panel
echo   -----------------------------------------
for /f "tokens=2 delims=:" %%a in ('ipconfig ^| findstr /R /C:"IPv4 Address"') do (
  set "ip=%%a"
  set "ip=!ip: =!"
  if not "!ip!"=="" echo   Open on this PC:      http://127.0.0.1:8080
  if not "!ip!"=="" echo   Open on phone/tablet: http://!ip!:8080
)
echo.
echo   Make sure mpv is running with: input-ipc-server=\\.\pipe\mpvsocket
echo   Press Ctrl+C to stop the server.
echo.
where py >nul 2>nul && (py -3 server.py) || (python server.py)
pause
