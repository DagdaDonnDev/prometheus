@echo off
REM ============================================================
REM  kill_ollama.bat - force-stop every Ollama process
REM
REM  For when Ollama hangs, a model won't unload, or the graphics
REM  card stays full after Prometheus closed. Stops the server, its
REM  model runners (/T = the whole tree) and the tray app, whichever
REM  copy they came from. Nothing is deleted; Prometheus starts its
REM  own again next time.
REM ============================================================
echo Stopping every Ollama process...
taskkill /F /T /IM "ollama app.exe" >nul 2>nul
taskkill /F /T /IM ollama.exe >nul 2>nul
taskkill /F /T /IM ollama_llama_server.exe >nul 2>nul

REM Check: anything still there?
tasklist /FI "IMAGENAME eq ollama.exe" 2>nul | find /I "ollama.exe" >nul
if errorlevel 1 (
    echo [OK] No Ollama is running now.
) else (
    echo [!] Some Ollama processes are still running - run this file as administrator:
    tasklist /FI "IMAGENAME eq ollama.exe"
)
pause
