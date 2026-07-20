@echo off
setlocal EnableExtensions
cd /d "%~dp0"

set "PYEXE="

REM Prefer py -3.13 (project developed/installed here)
where py >nul 2>nul
if not errorlevel 1 (
  py -3.13 -c "import sys" >nul 2>nul
  if not errorlevel 1 set "PYEXE=py -3.13"
)

REM Fallback: python on PATH
if not defined PYEXE (
  where python >nul 2>nul
  if not errorlevel 1 set "PYEXE=python"
)

REM Last resort: default py -3
if not defined PYEXE (
  where py >nul 2>nul
  if not errorlevel 1 set "PYEXE=py -3"
)

if not defined PYEXE (
  echo [ERROR] Python not found.
  echo Install Python 3.13+ and enable PATH / py launcher.
  echo.
  pause
  exit /b 1
)

echo Using: %PYEXE%
%PYEXE% -c "import arkreminder" >nul 2>nul
if errorlevel 1 (
  echo Package not installed for this Python. Installing...
  %PYEXE% -m pip install -e . 
  if errorlevel 1 (
    echo Install failed.
    pause
    exit /b 1
  )
)

%PYEXE% -m arkreminder gui
if errorlevel 1 (
  echo.
  echo Failed to start GUI.
  pause
  exit /b 1
)
endlocal
