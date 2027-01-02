# 每日定时运行脚本（Windows 本地计划任务使用）
param(
    [switch]$DryRun,
    [switch]$NoLlm
)

$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent $PSScriptRoot
Set-Location $ProjectRoot

$PythonExe = Join-Path $ProjectRoot ".venv\Scripts\python.exe"
if (-not (Test-Path $PythonExe)) {
    throw "未找到虚拟环境 Python：$PythonExe，请先创建 .venv 并安装依赖。"
}

$LogDir = Join-Path $ProjectRoot "logs"
New-Item -ItemType Directory -Force -Path $LogDir | Out-Null
$LogFile = Join-Path $LogDir ("run_" + (Get-Date -Format "yyyy-MM-dd") + ".log")

$env:PYTHONPATH = Join-Path $ProjectRoot "src"
$env:PYTHONIOENCODING = "utf-8"

$ArgsList = @("-m", "intel_agent", "run")
if ($DryRun) { $ArgsList += "--dry-run" }
if ($NoLlm) { $ArgsList += "--no-llm" }

"[$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')] Starting intel-agent..." | Tee-Object -FilePath $LogFile -Append
& $PythonExe @ArgsList 2>&1 | Tee-Object -FilePath $LogFile -Append
exit $LASTEXITCODE
