@echo off
cd /d "%~dp0"

pip install -e . >nul 2>nul
if not errorlevel 1 (
    echo 安装成功！
)
pause
