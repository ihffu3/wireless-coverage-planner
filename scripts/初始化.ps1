param([switch]$SkipBrowser)
$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $projectRoot
if (-not (Get-Command python -ErrorAction SilentlyContinue)) { throw '未找到 Python。请安装 Python 3.13+ 并加入 PATH。' }
if (-not (Get-Command npm.cmd -ErrorAction SilentlyContinue)) { throw '未找到 Node.js/npm。请安装 Node.js 24 LTS。' }
if (-not (Test-Path -LiteralPath '.venv/Scripts/python.exe')) { python -m venv .venv; if ($LASTEXITCODE) { throw '创建项目虚拟环境失败' } }
& '.venv/Scripts/python.exe' -m pip install -r backend/requirements.lock
if ($LASTEXITCODE) { throw '安装 Python 依赖失败；查看上方信息。' }
Push-Location -LiteralPath frontend
try {
    & npm.cmd ci
    if ($LASTEXITCODE) { throw '安装前端依赖失败' }
    & npm.cmd run build
    if ($LASTEXITCODE) { throw '生产构建失败' }
    if (-not $SkipBrowser) { & npx.cmd playwright install chromium; if ($LASTEXITCODE) { throw '测试浏览器安装失败；运行本软件不需要测试浏览器。' } }
} finally { Pop-Location }
Write-Host '初始化完成。双击“启动.cmd”运行。日常启动无需联网。'
