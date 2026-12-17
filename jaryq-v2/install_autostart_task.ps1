# Регистрирует фоновый автозапуск Jaryq v2 при старте Windows от имени SYSTEM
# с автоматическим перезапуском при сбое (без необходимости входа по RDP).

$ErrorActionPreference = 'Stop'
$TaskName = 'JaryqV2Server'
$RootDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$BatPath = Join-Path $RootDir 'start_jaryq_v2.bat'

$Action = New-ScheduledTaskAction -Execute 'cmd.exe' -Argument "/c `"`"$BatPath`" --daemon`"" -WorkingDirectory (Join-Path $RootDir 'backend')
$Trigger = New-ScheduledTaskTrigger -AtStartup
$Settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1) -ExecutionTimeLimit ([TimeSpan]::Zero)
$Principal = New-ScheduledTaskPrincipal -UserId 'SYSTEM' -LogonType ServiceAccount -RunLevel Highest

Register-ScheduledTask -TaskName $TaskName -Action $Action -Trigger $Trigger -Settings $Settings -Principal $Principal -Force | Out-Null
Write-Host "[OK] Задача автозапуска '$TaskName' зарегистрирована (AtStartup, SYSTEM)." -ForegroundColor Green
