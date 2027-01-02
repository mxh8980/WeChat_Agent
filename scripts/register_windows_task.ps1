# 一键注册 Windows 定时任务（默认每天 08:30 运行）
param(
    [string]$Time = "08:30",
    [string]$TaskName = "IntelAgentDailyReport"
)

$ErrorActionPreference = "Stop"
$ScriptPath = Join-Path $PSScriptRoot "run_daily.ps1"

$Action = New-ScheduledTaskAction `
    -Execute "powershell.exe" `
    -Argument "-NoProfile -ExecutionPolicy Bypass -File `"$ScriptPath`""

$Trigger = New-ScheduledTaskTrigger -Daily -At $Time
$Settings = New-ScheduledTaskSettingsSet `
    -StartWhenAvailable `
    -DontStopIfGoingOnBatteries `
    -AllowStartIfOnBatteries

Register-ScheduledTask `
    -TaskName $TaskName `
    -Action $Action `
    -Trigger $Trigger `
    -Settings $Settings `
    -Description "每天定时收集并分析 AI 与具身智能情报并推送到微信" `
    -Force

Write-Host "已注册 Windows 定时任务 '$TaskName'，每天 $Time 自动执行。" -ForegroundColor Green
Write-Host "查看任务：Get-ScheduledTask -TaskName $TaskName"
Write-Host "手动触发：Start-ScheduledTask -TaskName $TaskName"
