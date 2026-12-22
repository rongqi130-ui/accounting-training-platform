param(
    [switch]$Demo,
    [switch]$Kafka,
    [switch]$Check,
    [switch]$UpgradeQueue,
    [switch]$UpgradeIndexes,
    [string]$Address = "127.0.0.1:8000"
)
$ErrorActionPreference = 'Stop'
$Python = Join-Path $PSScriptRoot '.venv/Scripts/python.exe'
if (-not (Test-Path -LiteralPath $Python)) {
    $Python = Join-Path $PSScriptRoot '../accounting-training-platform/.venv/Scripts/python.exe'
}
$Parameters = @((Join-Path $PSScriptRoot 'tools/start_local_mysql.py'), '--address', $Address)
if ($UpgradeQueue) { $Parameters += '--upgrade-queue' }
if ($UpgradeIndexes) { $Parameters += '--upgrade-indexes' }
if ($Kafka) { $Parameters += '--kafka' }
if ($Demo) { $Parameters += '--demo' }
if ($Check) { $Parameters += '--check' }
& $Python @Parameters
if ($LASTEXITCODE) { throw "MySQL launch failed ($LASTEXITCODE). No fallback to SQLite." }
