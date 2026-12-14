# Registers the Windows task ai-dizi-sabah (the morning run), created DISABLED, and ai-dizi-devam (at logon: carries
# on a morning run the PC's power cut or shutdown stopped; does nothing otherwise), created DISABLED too.
# Started by register_morning_task.bat. -Check builds and prints the tasks without registering anything.
param([string]$Series = "vows", [switch]$Check)
$ErrorActionPreference = "Stop"
$Name = "ai-dizi-sabah"
$Root = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$Pythonw = Join-Path $Root ".venv-comfy\Scripts\pythonw.exe"

if (-not (Test-Path $Pythonw)) { Write-Host "Not found: $Pythonw"; exit 1 }
$Exists = -not $Check -and (Get-ScheduledTask -TaskName $Name -ErrorAction SilentlyContinue)

$Action = New-ScheduledTaskAction -Execute $Pythonw -Argument "scripts\morning_run.py $Series" -WorkingDirectory $Root
$Trigger = New-ScheduledTaskTrigger -Daily -At "06:00"
$Settings = New-ScheduledTaskSettingsSet -Disable -StartWhenAvailable -WakeToRun -MultipleInstances IgnoreNew `
    -ExecutionTimeLimit (New-TimeSpan -Hours 10)
# The task runs only while you are logged on (Interactive, no password stored): a morning you are not logged on has no run.
$Principal = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" -LogonType Interactive -RunLevel Limited
$Task = New-ScheduledTask -Action $Action -Trigger $Trigger -Settings $Settings -Principal $Principal `
    -Description "ai-dizi morning run: produce the next story day of $Series, upload it, write runs\$Series\reports\latest.md."

if ($Check) {
    Write-Host "Check only, nothing registered."
} elseif ($Exists) {
    $Task = Get-ScheduledTask -TaskName $Name
    Write-Host "A task named $Name already exists; left as it is (to make it again, run unregister_morning_task.bat first)."
} else {
    Register-ScheduledTask -TaskName $Name -InputObject $Task | Out-Null
    $Task = Get-ScheduledTask -TaskName $Name
    Write-Host "Registered task $Name."
}
Write-Host ("  Program:     " + $Task.Actions[0].Execute)
Write-Host ("  Arguments:   " + $Task.Actions[0].Arguments)
Write-Host ("  Start in:    " + $Task.Actions[0].WorkingDirectory)
Write-Host ("  Trigger:     daily at " + ([datetime]$Task.Triggers[0].StartBoundary).ToString("HH:mm"))
Write-Host ("  Enabled:     " + $Task.Settings.Enabled + "  (enable it later in Task Scheduler, or: Enable-ScheduledTask -TaskName $Name)")
Write-Host ("  Runs as:     " + $Task.Principal.UserId + ", only when this user is logged on (no password stored)")
Write-Host ("  Missed run:  start when available = " + $Task.Settings.StartWhenAvailable)
Write-Host ("  Wake PC:     " + $Task.Settings.WakeToRun)
Write-Host ("  Instances:   " + $Task.Settings.MultipleInstances + " (a second start is ignored while one runs)")
Write-Host ("  Time limit:  " + $Task.Settings.ExecutionTimeLimit)

# ai-dizi-devam: 3 minutes after you log on, morning_run.py --resume-only. It exits at once unless runs\morning.lock
# was left by a run that is no longer alive (cut off by a power cut or shutdown); then it carries that run on.
$ResumeName = "ai-dizi-devam"
if (-not $Check -and (Get-ScheduledTask -TaskName $ResumeName -ErrorAction SilentlyContinue)) {
    Write-Host "A task named $ResumeName already exists; left as it is."
    exit 0
}
$ResumeAction = New-ScheduledTaskAction -Execute $Pythonw -Argument "scripts\morning_run.py $Series --resume-only" -WorkingDirectory $Root
$ResumeTrigger = New-ScheduledTaskTrigger -AtLogOn -User "$env:USERDOMAIN\$env:USERNAME"
$ResumeTrigger.Delay = "PT3M"
$ResumeTask = New-ScheduledTask -Action $ResumeAction -Trigger $ResumeTrigger -Settings $Settings -Principal $Principal `
    -Description "ai-dizi: at logon, carry on a morning run of $Series that a power cut or shutdown stopped."
if (-not $Check) {
    Register-ScheduledTask -TaskName $ResumeName -InputObject $ResumeTask | Out-Null
    Write-Host "Registered task $ResumeName (disabled; enable it with the morning task)."
}
Write-Host ("  " + $ResumeName + ": " + $ResumeAction.Arguments + ", at logon of " + $ResumeTrigger.UserId + " after " + $ResumeTrigger.Delay)
