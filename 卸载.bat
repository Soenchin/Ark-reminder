@echo off
setlocal EnableExtensions
cd /d "%~dp0"

echo.
echo ========================================
echo   Arkreminder Uninstall
echo ========================================
echo.
echo This will:
echo   1. Delete scheduled tasks SyncNoon / SyncEvening / SendNext
echo   2. Delete SMTP auth code from Windows Credential Manager
echo   3. Optionally delete data\config.json and data\state.json
echo.
echo Source code folder will NOT be deleted.
echo.

set /p CONFIRM=Continue uninstall? (Y/N): 
if /I not "%CONFIRM%"=="Y" (
  echo Cancelled.
  pause
  exit /b 0
)

set "PYEXE="
where py >nul 2>nul
if not errorlevel 1 (
  py -3.13 -c "import sys" >nul 2>nul
  if not errorlevel 1 set "PYEXE=py -3.13"
)
if not defined PYEXE (
  where python >nul 2>nul
  if not errorlevel 1 set "PYEXE=python"
)
if not defined PYEXE (
  where py >nul 2>nul
  if not errorlevel 1 set "PYEXE=py -3"
)

echo.
echo [1/3] Remove scheduled tasks...
if defined PYEXE (
  %PYEXE% -m arkreminder uninstall-tasks
  if errorlevel 1 goto DELETE_TASKS_FALLBACK
) else (
  echo [WARN] Python not found, fallback to schtasks.
  goto DELETE_TASKS_FALLBACK
)
goto AFTER_TASKS

:DELETE_TASKS_FALLBACK
schtasks /Delete /TN "ArknightsReminder.SyncNoon" /F >nul 2>nul
schtasks /Delete /TN "ArknightsReminder.SyncEvening" /F >nul 2>nul
schtasks /Delete /TN "ArknightsReminder.SendNext" /F >nul 2>nul
echo Tried to delete 3 scheduled tasks (ignore if missing).

:AFTER_TASKS
echo.
echo [2/3] Remove SMTP password from Credential Manager...
if defined PYEXE (
  %PYEXE% -m arkreminder delete-password
) else (
  echo [SKIP] No Python. Delete manually in Credential Manager:
  echo Target name: Arkreminder.QQSMTP
)

echo.
echo [3/3] Local data
set /p DELDATA=Delete data\config.json and data\state.json? (Y/N): 
if /I "%DELDATA%"=="Y" (
  if exist "data\config.json" del /f /q "data\config.json"
  if exist "data\state.json" del /f /q "data\state.json"
  if exist "data\last_probe.json" del /f /q "data\last_probe.json"
  echo Local config/state deleted.
) else (
  echo Keep local data files.
)

echo.
echo ----------------------------------------
echo Uninstall finished.
echo Temporary stop only:
echo   py -3.13 -m arkreminder stop-tasks
echo or click Stop all tasks in Settings GUI.
echo ----------------------------------------
echo.
pause
endlocal