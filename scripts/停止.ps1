$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
$recordPath = Join-Path $projectRoot 'work/logs/server-process.json'
$runnerPath = Join-Path $PSScriptRoot 'run_server.py'
if (-not (Test-Path -LiteralPath $recordPath)) { Write-Host '本项目没有记录中的运行进程。'; exit 0 }
$record = Get-Content -LiteralPath $recordPath -Raw -Encoding UTF8 | ConvertFrom-Json
$serverInfo = Get-CimInstance Win32_Process -Filter "ProcessId = $($record.processId)" -ErrorAction SilentlyContinue
if ($serverInfo) {
    $recordCreationTicks = ([DateTimeOffset]$record.creationUtc).UtcDateTime.Ticks
    if (-not $serverInfo.CommandLine.Contains($runnerPath) -or $serverInfo.CreationDate.ToUniversalTime().Ticks -ne $recordCreationTicks) { throw '进程身份不匹配，拒绝停止。请检查日志中的进程记录。' }
    Stop-Process -Id $record.processId
}
Remove-Item -LiteralPath $recordPath
Write-Host '本项目服务已停止；项目与实验保存在 data 目录。'
