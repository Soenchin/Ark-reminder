@echo off
setlocal EnableExtensions
cd /d "%~dp0"

set "PY="

where py >nul 2>nul && set "PY=py -3"
if not defined PY where python >nul 2>nul && set "PY=python"

if not defined PY (
    echo 未找到 Python，请先安装 Python 3.13+
    pause
    exit /b 1
)

%PY% -c "import arkreminder" >nul 2>nul
if errorlevel 1 (
    echo 未安装，请先双击运行 "先运行这个.bat"
    pause
    exit /b 1
)

%PY% -m arkreminder gui
pause
