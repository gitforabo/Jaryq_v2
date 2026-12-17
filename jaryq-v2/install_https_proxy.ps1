# Устанавливает Caddy (если не установлен) и регистрирует его автозапуск при старте Windows
# для HTTPS reverse-proxy (:443 -> 127.0.0.1:8090).

$ErrorActionPreference = 'Stop'
$RootDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$CaddyDir = Join-Path $RootDir 'caddy'
$CaddyExe = Join-Path $CaddyDir 'caddy.exe'
$Caddyfile = Join-Path $RootDir 'Caddyfile'

New-Item -ItemType Directory -Force -Path $CaddyDir | Out-Null

if (-not (Test-Path $CaddyExe)) {
    Write-Host 'Скачиваю Caddy (Windows amd64)...' -ForegroundColor Cyan
    $Url = 'https://caddyserver.com/api/download?os=windows&arch=amd64'
    Invoke-WebRequest -Uri $Url -OutFile $CaddyExe -UseBasicParsing
}

& $CaddyExe validate --config "$Caddyfile"
if ($LASTEXITCODE -ne 0) {
    throw 'Ошибка валидации Caddyfile'
}

$TaskName = 'JaryqV2HttpsProxy'
$Action = New-ScheduledTaskAction -Execute $CaddyExe -Argument "run --config `"$Caddyfile`" --adapter caddyfile" -WorkingDirectory $RootDir
$Trigger = New-ScheduledTaskTrigger -AtStartup
$Settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1) -ExecutionTimeLimit ([TimeSpan]::Zero)
$Principal = New-ScheduledTaskPrincipal -UserId 'SYSTEM' -LogonType ServiceAccount -RunLevel Highest

Register-ScheduledTask -TaskName $TaskName -Action $Action -Trigger $Trigger -Settings $Settings -Principal $Principal -Force | Out-Null
Start-ScheduledTask -TaskName $TaskName
Write-Host "[OK] HTTPS reverse-proxy '$TaskName' установлен и запущен (HTTPS :8443 -> 127.0.0.1:8090)." -ForegroundColor Green
