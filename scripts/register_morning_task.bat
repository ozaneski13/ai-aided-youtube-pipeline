@echo off
rem Double-click once: registers the Windows task ai-dizi-sabah (morning run, daily 06:00), created DISABLED.
rem Usage: register_morning_task.bat [series]      default: vows
setlocal
set "SERIES=%~1"
if "%SERIES%"=="" set "SERIES=vows"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0register_morning_task.ps1" -Series %SERIES%
echo.
pause
