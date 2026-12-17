param([int]$Port = 8765, [switch]$NoBrowser)
$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
$pythonPath = Join-Path $projectRoot '.venv/Scripts/python.exe'
$runnerPath = Join-Path $PSScriptRoot 'run_server.py'
$logDir = Join-Path $projectRoot 'work/logs'
$recordPath = Join-Path $logDir 'server-process.json'
if (-not (Test-Path -LiteralPath $pythonPath) -or -not (Test-Path -LiteralPath (Join-Path $projectRoot 'frontend/dist/index.html'))) { throw '尚未初始化，请先运行“初始化.cmd”。' }
if ($Port -lt 1024 -or $Port -gt 65535) { throw '端口应为1024至65535。' }
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
if (Test-Path -LiteralPath $recordPath) {
    $record = Get-Content -LiteralPath $recordPath -Raw -Encoding UTF8 | ConvertFrom-Json
    $existing = Get-CimInstance Win32_Process -Filter "ProcessId = $($record.processId)" -ErrorAction SilentlyContinue
    $recordCreationTicks = ([DateTimeOffset]$record.creationUtc).UtcDateTime.Ticks
    if ($existing -and $existing.CommandLine.Contains($runnerPath) -and $existing.CreationDate.ToUniversalTime().Ticks -eq $recordCreationTicks) {
        Write-Host "本项目已启动：http://127.0.0.1:$($record.port)"
        if (-not $NoBrowser) { Start-Process "http://127.0.0.1:$($record.port)" }
        exit 0
    }
    Remove-Item -LiteralPath $recordPath
}
$listener = Get-NetTCPConnection -State Listen -LocalPort $Port -ErrorAction SilentlyContinue
if ($listener) { throw "端口 $Port 已被其他服务占用。请使用 scripts/启动.ps1 -Port 8766；不会关闭其他服务。" }
$serverProcess = Start-Process -FilePath $pythonPath -ArgumentList @("`"$runnerPath`"", "$Port") -WorkingDirectory $projectRoot -WindowStyle Hidden -RedirectStandardOutput (Join-Path $logDir 'server.stdout.log') -RedirectStandardError (Join-Path $logDir 'server.stderr.log') -PassThru
$serverInfo = Get-CimInstance Win32_Process -Filter "ProcessId = $($serverProcess.Id)"
@{processId=$serverProcess.Id; creationUtc=$serverInfo.CreationDate.ToUniversalTime().ToString('o'); runner=$runnerPath; port=$Port} | ConvertTo-Json | Set-Content -LiteralPath $recordPath -Encoding utf8
$ready = $false
for ($attempt=0; $attempt -lt 40; $attempt++) {
    if ($serverProcess.HasExited) { break }
    try { $health = Invoke-RestMethod -Uri "http://127.0.0.1:$Port/api/health" -TimeoutSec 1; if ($health.status -eq 'ready') { $ready=$true; break } } catch { }
    Start-Sleep -Milliseconds 250
}
if (-not $ready) { throw "本机启动失败。日志：$logDir/server.stderr.log；运行停止入口后修复并重试。" }
Write-Host "已启动：http://127.0.0.1:$Port（仅本机）。日志：$logDir"
if (-not $NoBrowser) { Start-Process "http://127.0.0.1:$Port" }
