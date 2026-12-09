@echo off
REM ============================================================
REM  stop_all.bat - stop everything running from this Prometheus
REM  folder (Ollama and its model runners, Python, Piper, imports,
REM  downloads) WITHOUT ejecting the drive. For when Ollama hangs or
REM  the graphics card stays full. Prometheus is asked to close first
REM  so it saves. To take the USB out: "Stop and eject.bat" in the
REM  top folder.
REM ============================================================
setlocal
set "APP=%~dp0"
set "APP=%APP:~0,-1%"
for %%I in ("%APP%\..") do set "TOP=%%~fI"
powershell -NoProfile -ExecutionPolicy Bypass -File "%APP%\tools\stop_all.ps1" -Top "%TOP%" -NoEject
pause
