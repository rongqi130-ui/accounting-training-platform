param(
    [ValidateSet('Start','Status','Stop')]
    [string]$Action = 'Start',
    [string]$Address = '127.0.0.1:8000',
    [ValidateRange(1,64)]
    [int]$Threads = 4,
    [switch]$Demo,
    [ValidateSet('Recovery','Original')]
    [string]$KafkaData = 'Recovery',
    [string]$JavaHome = '',
    [ValidateSet(1,2,4,8)]
    [int]$WebProcesses = 1,
    [switch]$Nginx,
    [string]$NginxHome = ''
)
$ErrorActionPreference = 'Stop'
$Python = Join-Path $PSScriptRoot '.venv/Scripts/python.exe'
if (-not (Test-Path -LiteralPath $Python)) {
    $Python = Join-Path $PSScriptRoot '../accounting-training-platform/.venv/Scripts/python.exe'
}
$Parameters = @((Join-Path $PSScriptRoot 'tools/campus_supervisor.py'),
    $Action.ToLowerInvariant(), '--address', $Address, '--threads', $Threads,
    '--kafka-data', $KafkaData.ToLowerInvariant(), '--web-processes', $WebProcesses)
if ($Nginx) { $Parameters += '--nginx' }
if ($NginxHome) { $Parameters += @('--nginx-home', $NginxHome) }
if ($Demo) { $Parameters += '--demo' }
if ($JavaHome) { $Parameters += @('--java-home', $JavaHome) }
& $Python @Parameters
if ($LASTEXITCODE) { throw "Campus launch failed ($LASTEXITCODE). No fallback to SQLite." }
