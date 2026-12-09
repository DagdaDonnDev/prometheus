@echo off
REM ============================================================
REM  Stop and eject.bat - close Prometheus and everything it started,
REM  then eject the USB stick / SD card it is on.
REM
REM  Prometheus is asked to close first (it saves your chats), then
REM  anything still running from this folder is stopped: Ollama and
REM  its model runners, Python, Piper, imports, map downloads.
REM  Programs from anywhere else are never touched.
REM  The work is done by app\tools\stop_all.ps1.
REM ============================================================
setlocal
set "TOP=%~dp0"
set "TOP=%TOP:~0,-1%"
REM Run from a copy in TEMP, with TEMP as the current folder: a window
REM whose current folder is on the stick would stop Windows ejecting it
copy /Y "%TOP%\app\tools\stop_all.ps1" "%TEMP%\prometheus_stop_all.ps1" >nul
cd /d "%TEMP%"
powershell -NoProfile -ExecutionPolicy Bypass -File "%TEMP%\prometheus_stop_all.ps1" -Top "%TOP%"
del "%TEMP%\prometheus_stop_all.ps1" >nul 2>nul
echo.
pause
