@echo off
rem Smoke test for the scheduled run: double-click this file once from Explorer (outside the Claude app).
rem It checks the three Python environments, the GPU, ffmpeg and the recogniser model, and writes everything to
rem runs\_smoke\smoke.log. The window closes by itself when done.
setlocal
set "ROOT=%~dp0.."
cd /d "%ROOT%"
if not exist "runs\_smoke" mkdir "runs\_smoke"
set "LOG=runs\_smoke\smoke.log"
echo ==== %DATE% %TIME% >> "%LOG%"
echo -- where the comfy environment's base python points: >> "%LOG%"
type ".venv-comfy\pyvenv.cfg" >> "%LOG%" 2>&1
dir "%APPDATA%\uv\python" >> "%LOG%" 2>&1
for %%V in (comfy tts dl) do (
  if exist ".venv-%%V\Scripts\python.exe" (
    ".venv-%%V\Scripts\python.exe" scripts\smoke_check.py %%V >> "%LOG%" 2>&1
  ) else (
    echo FAIL .venv-%%V has no python.exe >> "%LOG%"
  )
)
echo -- windowless start (pythonw): >> "%LOG%"
".venv-comfy\Scripts\pythonw.exe" scripts\smoke_check.py comfy_pythonw > "runs\_smoke\pythonw.log" 2>&1
type "runs\_smoke\pythonw.log" >> "%LOG%" 2>&1
echo -- morning run, dry run (pythonw, nothing is produced or uploaded): >> "%LOG%"
".venv-comfy\Scripts\pythonw.exe" scripts\morning_run.py vows --dry-run > "runs\_smoke\morning_dry.log" 2>&1
type "runs\_smoke\morning_dry.log" >> "%LOG%" 2>&1
echo ==== done %TIME% >> "%LOG%"
exit /b 0
