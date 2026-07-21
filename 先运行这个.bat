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

echo Installing with: %PY%
%PY% -m pip install --user -e .
if errorlevel 1 (
    echo.
    echo Installation failed. Read the error above, then try again.
    pause
    exit /b 1
)

echo.
echo Installation complete. You can now open formal program.bat.
pause
