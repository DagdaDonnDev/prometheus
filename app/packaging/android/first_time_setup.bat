@echo off
setlocal enableextensions
title Prometheus - set up this computer to build the phone app
REM One click: everything a new computer needs to build the phone app (Prometheus.apk).
REM   1. Ubuntu in WSL (and WSL itself, if it's off)
REM   2. inside WSL, first_time_setup.sh (beside this file): the Linux packages, Python 3.11,
REM      buildozer, Java 17, the Android SDK and NDK, the debug key, the p4a recipes and
REM      buildozer.spec's paths
REM Safe to run again: anything already there is skipped. If Windows has to turn WSL on
REM first, that needs a restart; then run this again to finish.
REM Exit codes are compared exactly (neq 0): wsl.exe fails with negative codes, which
REM "if errorlevel 1" never sees.
echo === Prometheus: set up this computer to build the phone app ===
echo.

REM -- 1. Ubuntu in WSL, for the Android build -------------------------------
REM (<nul: a Linux that hasn't made its account yet can't sit waiting for one)
wsl.exe -e true <nul >nul 2>&1
if %errorlevel% equ 0 goto have_wsl
echo [1/2] Ubuntu in WSL, for Prometheus.apk: installing Ubuntu 24.04 (a few minutes)
wsl.exe --install -d Ubuntu-24.04 --no-launch
if %errorlevel% neq 0 (
    echo   Turning WSL on needs administrator rights: Windows asks for permission.
    powershell -NoProfile -Command "Start-Process wsl.exe -ArgumentList '--install','-d','Ubuntu-24.04','--no-launch' -Verb RunAs -Wait"
)
echo.
echo   Ubuntu now opens once, to make your Linux account: type a user name, then a
echo   password twice (typing a password shows nothing - that's normal). When you
echo   see a line ending in $, type exit and press Enter.
echo.
wsl.exe -d Ubuntu-24.04
wsl.exe -e true <nul >nul 2>&1
if %errorlevel% equ 0 goto have_wsl
echo.
echo   Ubuntu isn't ready yet: Windows needs a restart to finish turning WSL on.
echo   Restart, then double-click this file again.
pause
exit /b 0
:have_wsl
echo [1/2] Ubuntu in WSL, for Prometheus.apk: ready
echo.

REM -- 2. The Android build tools, inside WSL ---------------------------------
echo [2/2] The Android build tools, inside WSL. The first time takes 20-40 minutes,
echo   and asks for your Linux password once.
set "WSL_PATH="
for /f "usebackq delims=" %%P in (`wsl.exe wslpath -a "%~dp0."`) do set "WSL_PATH=%%P"
if not defined WSL_PATH (
    echo ERROR: couldn't find this folder from inside WSL.
    pause
    exit /b 1
)
wsl.exe bash -ic "cd '%WSL_PATH%' && bash ./first_time_setup.sh"
if %errorlevel% neq 0 (
    echo.
    echo FAILED - see the error above. Fix it and double-click this file again:
    echo the steps that finished are skipped.
    pause
    exit /b 1
)
echo.
echo === This computer is ready to build the phone app ===
echo   Prometheus.apk: double-click app\packaging\android\clean_build_android.bat
pause
