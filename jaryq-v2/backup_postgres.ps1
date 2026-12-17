# Ежедневный автоматический бэкап PostgreSQL (jaryq_v2) через pg_dump (custom format .dump)
# Хранит последние 30 копий в E:\Oralj3\jaryq-v2\backups\

$ErrorActionPreference = 'Stop'
$RootDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$EnvPath = Join-Path $RootDir 'backend\.env'
$BackupDir = Join-Path $RootDir 'backups'
$KeepDays = 30

New-Item -ItemType Directory -Force -Path $BackupDir | Out-Null

# Поиск pg_dump.exe
$PgDump = (Get-Command pg_dump -ErrorAction SilentlyContinue | Select-Object -ExpandProperty Source -First 1)
if (-not $PgDump) {
    $Found = Get-ChildItem 'C:\Program Files\PostgreSQL\*\bin\pg_dump.exe' -ErrorAction SilentlyContinue |
        Sort-Object FullName -Descending | Select-Object -First 1
    if ($Found) { $PgDump = $Found.FullName }
}
if (-not $PgDump) {
    throw 'pg_dump.exe не найден! Установите PostgreSQL client tools или добавьте bin в PATH.'
}

# Извлекаем POSTGRES_DSN из backend\.env
$DsnLine = Get-Content $EnvPath -Encoding UTF8 | Where-Object { $_ -match '^POSTGRES_DSN=' } | Select-Object -First 1
if (-not $DsnLine) {
    throw "POSTGRES_DSN не найден в $EnvPath"
}
$RawDsn = ($DsnLine -replace '^POSTGRES_DSN=', '').Trim()
# Преобразуем postgresql+psycopg://... в стандартный URI postgresql://... для libpq
$PgUri = $RawDsn -replace '^postgresql\+[^:]+://', 'postgresql://'

$Stamp = Get-Date -Format 'yyyy-MM-dd_HH-mm-ss'
$OutFile = Join-Path $BackupDir "jaryq_v2_$Stamp.dump"

& $PgDump --format=custom --compress=9 --no-owner --no-privileges --file="$OutFile" "$PgUri"
if ($LASTEXITCODE -ne 0) {
    if (Test-Path $OutFile) { Remove-Item $OutFile -Force -ErrorAction SilentlyContinue }
    throw "pg_dump завершился с ошибкой (код $LASTEXITCODE)"
}

$SizeMb = [math]::Round((Get-Item $OutFile).Length / 1MB, 2)
Write-Host "[OK] Бэкап создан: $OutFile ($SizeMb МБ)" -ForegroundColor Green

# Ротация: удаляем архивы старше $KeepDays дней
$Cutoff = (Get-Date).AddDays(-$KeepDays)
$Removed = 0
Get-ChildItem -Path $BackupDir -Filter 'jaryq_v2_*.dump' | Where-Object { $_.LastWriteTime -lt $Cutoff } | ForEach-Object {
    Remove-Item $_.FullName -Force -ErrorAction SilentlyContinue
    $Removed++
}
if ($Removed -gt 0) {
    Write-Host "[CLEANUP] Удалено устаревших бэкапов (>$KeepDays дн.): $Removed"
}
