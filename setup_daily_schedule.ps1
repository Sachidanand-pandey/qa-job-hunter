param(
    [string]$Time = "05:40"
)

$ProjectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$EnvFile = Join-Path $ProjectRoot ".env"
if (-not $PSBoundParameters.ContainsKey("Time") -and (Test-Path $EnvFile)) {
    $Match = Get-Content $EnvFile | Where-Object { $_ -match '^\s*DAILY_RUN_TIME\s*=\s*(.+)$' } | Select-Object -First 1
    if ($Match -and $Match -match '^\s*DAILY_RUN_TIME\s*=\s*(.+)$') {
        $Time = $Matches[1].Trim()
    }
}
$VenvPython = Join-Path $ProjectRoot ".venv\Scripts\python.exe"
$PythonExe = if (Test-Path $VenvPython) { $VenvPython } else { (Get-Command python -ErrorAction Stop).Source }
$ScriptPath = Join-Path $ProjectRoot "run_daily.py"

$TaskName = "QAJobHunterDailyReport"
$Action = New-ScheduledTaskAction `
    -Execute $PythonExe `
    -Argument "`"$ScriptPath`"" `
    -WorkingDirectory $ProjectRoot

$Trigger = New-ScheduledTaskTrigger -Daily -At $Time
$Settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries

Register-ScheduledTask `
    -TaskName $TaskName `
    -Action $Action `
    -Trigger $Trigger `
    -Settings $Settings `
    -Description "Daily QA Automation (3-5 yrs) job scan and Telegram + Excel report." `
    -Force | Out-Null

Write-Host "Scheduled task '$TaskName' registered!" -ForegroundColor Green
Write-Host "  Runs daily at : $Time"
Write-Host "  Python        : $PythonExe"
Write-Host "  Working dir   : $ProjectRoot"
