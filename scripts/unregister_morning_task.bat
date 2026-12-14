@echo off
rem Double-click to remove the Windows tasks ai-dizi-sabah (the morning run) and ai-dizi-devam (its logon resume).
rem Nothing else is touched.
powershell.exe -NoProfile -ExecutionPolicy Bypass -Command "if (Get-ScheduledTask -TaskName 'ai-dizi-sabah' -ErrorAction SilentlyContinue) { Unregister-ScheduledTask -TaskName 'ai-dizi-sabah' -Confirm:$false; Write-Host 'Removed task ai-dizi-sabah.' } else { Write-Host 'No task named ai-dizi-sabah; nothing changed.' }; if (Get-ScheduledTask -TaskName 'ai-dizi-devam' -ErrorAction SilentlyContinue) { Unregister-ScheduledTask -TaskName 'ai-dizi-devam' -Confirm:$false; Write-Host 'Removed task ai-dizi-devam.' }"
echo.
pause
