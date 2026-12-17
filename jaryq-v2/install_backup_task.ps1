# Регистрирует ежедневный автоматический бэкап PostgreSQL (jaryq_v2) в 03:30 в планировщике Windows.

$ErrorActionPreference = 'Stop'
$TaskName = 'JaryqV2DailyBackup'
$RootDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$ScriptPath = Join-Path $RootDir 'backup_postgres.ps1'

$Action = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument "-NoProfile -ExecutionPolicy Bypass -File `"$ScriptPath`"" -WorkingDirectory $RootDir
$Trigger = New-ScheduledTaskTrigger -Daily -At '03:30'
$Settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable -ExecutionTimeLimit (New-TimeSpan -Hours 1)
$Principal = New-ScheduledTaskPrincipal -UserId 'SYSTEM' -LogonType ServiceAccount -RunLevel Highest

Register-ScheduledTask -TaskName $TaskName -Action $Action -Trigger $Trigger -Settings $Settings -Principal $Principal -Force | Out-Null
Write-Host "[OK] Ежедневный бэкап '$TaskName' зарегистрирован (ежедневно в 03:30, SYSTEM)." -ForegroundColor Green
