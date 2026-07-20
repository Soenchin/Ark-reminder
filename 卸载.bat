@echo off
chcp 65001 >nul
setlocal EnableExtensions

REM ============================================================
REM  Arkreminder 卸载脚本
REM  - 删除 3 个 Windows 计划任务
REM  - 删除 Windows 凭据管理器中的 SMTP 授权码
REM  - 可选删除本地 data 配置/状态
REM  不会删除本项目源码目录本身
REM ============================================================

cd /d "%~dp0"

echo.
echo ========================================
echo   明日方舟活动邮件提醒器 - 卸载
echo ========================================
echo.
echo 将执行：
echo   1. 删除计划任务 SyncNoon / SyncEvening / SendNext
echo   2. 删除凭据管理器中的 SMTP 授权码
echo   3. 询问是否删除 data\config.json 与 data\state.json
echo.
echo 源码目录不会被删除。
echo.

set /p CONFIRM=确定卸载？(Y/N): 
if /I not "%CONFIRM%"=="Y" (
  echo 已取消。
  pause
  exit /b 0
)

where python >nul 2>nul
if errorlevel 1 (
  echo [警告] 找不到 python，将只尝试用 schtasks 删任务。
  goto DELETE_TASKS_FALLBACK
)

echo.
echo [1/3] 删除计划任务...
python -m arkreminder uninstall-tasks
if errorlevel 1 (
  echo [警告] python 卸载任务失败，改用 schtasks 兜底...
  goto DELETE_TASKS_FALLBACK
)
goto AFTER_TASKS

:DELETE_TASKS_FALLBACK
schtasks /Delete /TN "ArknightsReminder.SyncNoon" /F >nul 2>nul
schtasks /Delete /TN "ArknightsReminder.SyncEvening" /F >nul 2>nul
schtasks /Delete /TN "ArknightsReminder.SendNext" /F >nul 2>nul
echo 已尝试删除 3 个计划任务（不存在则忽略）。

:AFTER_TASKS
echo.
echo [2/3] 删除 SMTP 授权码...
where python >nul 2>nul
if errorlevel 1 (
  echo [跳过] 无 python，无法调用 delete-password。
  echo 可手动打开：控制面板 - 凭据管理器 - Windows 凭据
  echo 删除目标：Arkreminder.QQSMTP
) else (
  python -m arkreminder delete-password
)

echo.
echo [3/3] 本地数据
set /p DELDATA=是否删除 data\config.json 与 data\state.json？(Y/N): 
if /I "%DELDATA%"=="Y" (
  if exist "data\config.json" del /f /q "data\config.json"
  if exist "data\state.json" del /f /q "data\state.json"
  if exist "data\last_probe.json" del /f /q "data\last_probe.json"
  echo 已删除本地配置/状态文件。
) else (
  echo 保留本地 data 文件。
)

echo.
echo ----------------------------------------
echo 卸载完成。
echo 若只想临时停用而不是卸载，请改用：
echo   python -m arkreminder stop-tasks
echo 或在设置界面点「停止全部任务」。
echo ----------------------------------------
echo.
pause
endlocal
