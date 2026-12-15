@echo off
REM ============================================================
REM  make_release.bat - make the zips for the download page
REM  (tools\make_release.py). Double-click it; it asks what to
REM  put in, then opens the folder they're in (app\dist\release).
REM
REM    Prometheus-<version>.zip        the app: code + portable Python
REM    Prometheus-Library-<date>.zip   your books (if you say yes)
REM    Prometheus-Wikipedia-<date>.zip Wikipedia (if you say yes)
REM    SHA256SUMS.txt                  to check a download arrived whole
REM
REM  The app zip never holds your books, chats, memory, models,
REM  maps or voices - only what's in git, plus the portable Python.
REM ============================================================
setlocal
cd /d "%~dp0"

REM Step 1: a Python - the portable one in this folder first
set "PY="
if exist "runtime\python\python.exe" (
  set "PY=runtime\python\python.exe"
  set "PYTHONNOUSERSITE=1"
  runtime\python\python.exe tools\make_portable.py --fix-runtime >nul
)
for %%P in ("python" "py -3" "python3") do (
  if not defined PY (
    %%~P -c "import sys" >nul 2>nul && set "PY=%%~P"
  )
)
if not defined PY (
  echo No Python found. Run setup.bat first, or install Python from python.org.
  pause
  exit /b 1
)

echo.
echo  Make a Prometheus release
echo  =========================
echo  The app zip is always made.
echo.

REM Step 2: what else goes in
set "ARGS="
choice /C YN /M "Put your library (your books) in its own zip beside it"
if errorlevel 2 goto wiki
set "ARGS=%ARGS% --library"
echo   Check you may share every book in it before you put it online.
choice /C YN /M "Carry the meaning search in it too (bigger; a new copy searches by meaning straight away)"
if errorlevel 2 goto wiki
set "ARGS=%ARGS% --vectors"

:wiki
if not exist "knowledge_base\wikipedia_full.sqlite" if not exist "knowledge_base\wikipedia\" goto runtime
choice /C YN /M "Put Wikipedia in its own zip beside it (several GB)"
if errorlevel 2 goto runtime
set "ARGS=%ARGS% --wikipedia"

:runtime
if exist "runtime\python\python.exe" goto make
echo.
echo   No portable Python in this folder: Windows users will need Python installed.
echo   (tools\make_portable.py --only python makes one - then run this again.)

:make
echo.
echo Using: %PY%
%PY% tools\make_release.py %ARGS%
if errorlevel 1 (
  echo.
  echo The release wasn't made - see the lines above.
  pause
  exit /b 1
)

REM Step 3: show them
if exist "dist\release" start "" "%~dp0dist\release"
echo.
pause
