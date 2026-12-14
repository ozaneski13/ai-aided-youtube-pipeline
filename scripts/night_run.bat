@echo off
rem Night run for Windows Task Scheduler: the next 3 unfinished episodes of one series.
rem Usage: night_run.bat [series] [count]      defaults: vows 3
rem Register it with "Run whether user is logged on or not" so no window opens (see docs/engineering-log.md).
setlocal
set "ROOT=%~dp0.."
set "SERIES=%~1"
if "%SERIES%"=="" set "SERIES=vows"
set "COUNT=%~2"
if "%COUNT%"=="" set "COUNT=3"
cd /d "%ROOT%"
if not exist "runs\%SERIES%\nights" mkdir "runs\%SERIES%\nights"
"%ROOT%\.venv-comfy\Scripts\python.exe" "%ROOT%\scripts\night_run.py" %SERIES% --next %COUNT% >> "runs\%SERIES%\nights\scheduler.log" 2>&1
exit /b %ERRORLEVEL%
