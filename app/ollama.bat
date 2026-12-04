@echo off
REM ============================================================
REM  ollama.bat - the ollama command, on Prometheus's own copy
REM
REM  Typing "ollama" in a command window says "not recognised" when
REM  Ollama only lives in this folder (a USB copy): it isn't on PATH.
REM  In this folder, "ollama list", "ollama ps", "ollama pull NAME"
REM  run this file instead (PowerShell: .\ollama list) - same commands,
REM  Prometheus's Ollama (app\ollama, or an installed one) and its
REM  models (app\models).
REM ============================================================
setlocal
pushd "%~dp0"

REM Step 1: a Python - the portable one in this folder first
set "PY="
if exist "runtime\python\python.exe" set "PY=runtime\python\python.exe"
if defined PY set "PYTHONNOUSERSITE=1"
if defined PY %PY% tools\make_portable.py --fix-runtime
if not defined PY ( where python >nul 2>nul && set "PY=python" )
if not defined PY ( where py >nul 2>nul && set "PY=py -3" )

REM Step 2: no Python at all - run the folder's ollama.exe straight
if not defined PY goto :no_python

REM Step 3: Prometheus finds Ollama, its port and its models, then runs the command
%PY% -m core.ai.ollama_local --cli %*
set "CODE=%ERRORLEVEL%"
popd
exit /b %CODE%

:no_python
if not exist "ollama\ollama.exe" (
    echo Ollama isn't in this folder and no Python was found to look for it.
    popd
    exit /b 1
)
set "OLLAMA_MODELS=%CD%\models"
set "OLLAMA_HOST=127.0.0.1:11435"
"ollama\ollama.exe" %*
set "CODE=%ERRORLEVEL%"
popd
exit /b %CODE%
