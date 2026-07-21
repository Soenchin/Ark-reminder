@echo off
setlocal EnableExtensions
cd /d "%~dp0"

set "PY="
where py >nul 2>nul && set "PY=py -3"
if not defined PY where python >nul 2>nul && set "PY=python"

if not defined PY (
    echo Python was not found. Please install Python 3.13 or newer first.
    pause
    exit /b 1
)

%PY% -c "import arkreminder" >nul 2>nul
if errorlevel 1 (
    echo Arkreminder is not installed for this Python.
    echo Please run "first run this.bat" first.
    pause
    exit /b 1
)

%PY% -m arkreminder gui
pause
