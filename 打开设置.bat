@echo off
chcp 65001 >nul
cd /d "%~dp0"
python -m arkreminder gui
if errorlevel 1 (
  echo.
  echo 启动失败。请确认已安装 Python 3.13+，并在本目录执行：
  echo   python -m pip install -e .
  echo.
  pause
)
