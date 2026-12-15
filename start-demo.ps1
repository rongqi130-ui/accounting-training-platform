<#
.SYNOPSIS
  启动 V0.3.0 本地教学演示（隔离演示数据库，默认仅监听 127.0.0.1）。

.DESCRIPTION
  - 数据库、附件与上传临时文件统一放在独立状态目录（默认 <仓库>\.demo-state），
    不读取、不覆盖仓库根目录的 db.sqlite3，也不依赖其他仓库的运行数据库。
  - 首次启动且尚未初始化演示资源时，按需提示输入演示密码并执行
    seed_teaching_demo --confirm-isolated-demo；已有演示数据时直接启动，
    不重复初始化、不重置密码。
  - 演示密码不会写入脚本、仓库或日志。

.PARAMETER Port
  监听端口，默认 8000。

.PARAMETER Python
  Python 解释器路径，默认优先使用仓库 .venv\Scripts\python.exe，否则使用 PATH 中的 python。

.PARAMETER StateDir
  隔离演示状态目录，默认 <仓库>\.demo-state。必须是独立的演示目录。

.PARAMETER SkipSeed
  跳过演示资源初始化（例如稍后手动初始化，或只想启动已有演示库）。

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File .\start-demo.ps1
  powershell -ExecutionPolicy Bypass -File .\start-demo.ps1 -Port 8010
#>
param(
    [int]$Port = 8000,
    [string]$Python = "",
    [string]$StateDir = "",
    [switch]$SkipSeed
)

$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location -LiteralPath $RepoRoot

if (-not $Python) {
    $venvPython = Join-Path $RepoRoot ".venv\Scripts\python.exe"
    if (Test-Path -LiteralPath $venvPython) {
        $Python = $venvPython
    } else {
        $Python = "python"
    }
}

if (-not $StateDir) {
    $StateDir = Join-Path $RepoRoot ".demo-state"
}
$StateDir = [System.IO.Path]::GetFullPath($StateDir)

# 明确拒绝把演示状态目录指向仓库根目录或其他已有数据库所在位置。
if ($StateDir.TrimEnd('\', '/') -eq $RepoRoot.TrimEnd('\', '/')) {
    throw "演示状态目录不能是仓库根目录，请使用独立的隔离目录（默认 .demo-state）。"
}

New-Item -ItemType Directory -Force -Path $StateDir | Out-Null
New-Item -ItemType Directory -Force -Path (Join-Path $StateDir "uploads") | Out-Null
New-Item -ItemType Directory -Force -Path (Join-Path $StateDir "attachments") | Out-Null

$env:TEACHING_DEMO_STATE = $StateDir
$env:DJANGO_SETTINGS_MODULE = "platform_config.settings_demo"

function Invoke-DemoPython {
    param([string[]]$Arguments)
    & $Python @Arguments
    if ($LASTEXITCODE -ne 0) {
        throw "命令执行失败（退出码 $LASTEXITCODE）：$Python $($Arguments -join ' ')"
    }
}

# 检查解释器与 Django 是否可用，缺失时给出明确安装步骤而不是自动改环境。
& $Python -c "import django" 2>$null
if ($LASTEXITCODE -ne 0) {
    Write-Host "未找到可用的 Django（解释器：$Python）。请先在本仓库创建虚拟环境并安装依赖：" -ForegroundColor Yellow
    Write-Host "  python -m venv .venv"
    Write-Host "  .\.venv\Scripts\python.exe -m pip install -r requirements.txt"
    exit 1
}

$Database = Join-Path $StateDir "demo.sqlite3"
Write-Host "隔离演示数据库：$Database"
Write-Host "监听地址：http://127.0.0.1:$Port/"

Invoke-DemoPython @("manage.py", "migrate", "--noinput", "--settings=platform_config.settings_demo")

$Seeded = (& $Python manage.py shell -c "from django.contrib.auth import get_user_model; print('YES' if get_user_model().objects.filter(username='demo_teacher').exists() else 'NO')" --settings=platform_config.settings_demo 2>$null | Select-Object -Last 1)
$Seeded = ("$Seeded").Trim()

if ($Seeded -eq "YES") {
    Write-Host "检测到已有演示数据：保留现有账号、任务与成绩，不重复初始化，不重置密码。" -ForegroundColor Green
} elseif ($SkipSeed) {
    Write-Host "未检测到演示资源，已按 -SkipSeed 跳过初始化；可稍后手动运行 seed_teaching_demo。" -ForegroundColor Yellow
} else {
    Write-Host "首次启动：尚未初始化教学演示资源，需要设置演示账号密码（至少 12 位，仅对新建账号生效）。"
    if ($env:TEACHING_DEMO_PASSWORD) {
        $First = $env:TEACHING_DEMO_PASSWORD
        $Second = $env:TEACHING_DEMO_PASSWORD
        Write-Host "使用环境变量 TEACHING_DEMO_PASSWORD 中的演示密码进行初始化。"
    } else {
        $Secure = Read-Host "请输入演示密码" -AsSecureString
        $Confirm = Read-Host "请再次输入演示密码" -AsSecureString
        $First = [Runtime.InteropServices.Marshal]::PtrToStringAuto([Runtime.InteropServices.Marshal]::SecureStringToBSTR($Secure))
        $Second = [Runtime.InteropServices.Marshal]::PtrToStringAuto([Runtime.InteropServices.Marshal]::SecureStringToBSTR($Confirm))
    }
    try {
        if ($First -ne $Second) {
            throw "两次输入的密码不一致，未初始化演示资源。"
        }
        if ($First.Length -lt 12) {
            throw "演示密码至少 12 个字符，未初始化演示资源。"
        }
        $env:TEACHING_DEMO_PASSWORD = $First
        try {
            Invoke-DemoPython @("manage.py", "seed_teaching_demo", "--confirm-isolated-demo", "--settings=platform_config.settings_demo")
        } finally {
            Remove-Item Env:TEACHING_DEMO_PASSWORD -ErrorAction SilentlyContinue
        }
    } finally {
        $First = $null
        $Second = $null
        if ($Secure) { $Secure.Dispose() }
        if ($Confirm) { $Confirm.Dispose() }
    }
}

Write-Host ""
Write-Host "演示账号：教师 demo_teacher（一班，含五套动态案例） / demo_other_teacher（二班）"
Write-Host "          学生 demo_student01 - demo_student12（密码为初始化时设置的演示密码）"
Write-Host "体验场景见 docs/release-demo/README.md；按 Ctrl+C 停止服务。"
Write-Host ""

& $Python manage.py runserver "127.0.0.1:$Port" --settings=platform_config.settings_demo
