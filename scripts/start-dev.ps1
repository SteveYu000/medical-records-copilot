param([switch]$InstallDependencies)
$ErrorActionPreference = 'Stop'
$projectRoot = [System.IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..'))
$backendRoot = Join-Path $projectRoot 'backend'
$frontendRoot = Join-Path $projectRoot 'frontend'
$pythonExe = Join-Path $projectRoot '.venv\Scripts\python.exe'
$workRoot = Join-Path $projectRoot 'work'
$pidPath = Join-Path $workRoot 'dev-pids.json'
if (-not (Test-Path -LiteralPath $pythonExe)) { throw '请先按 README 建立 .venv 并安装依赖。' }
if (Test-Path -LiteralPath $pidPath) { throw '已有启动记录，请先运行 scripts/stop-dev.ps1。' }
New-Item -ItemType Directory -Path $workRoot -Force | Out-Null
if (-not (Test-Path -LiteralPath (Join-Path $backendRoot '.env'))) {
    Copy-Item -LiteralPath (Join-Path $backendRoot '.env.example') -Destination (Join-Path $backendRoot '.env')
}
Push-Location $backendRoot
try {
    if ($InstallDependencies) {
        & $pythonExe -m pip install -r requirements.lock
        if ($LASTEXITCODE -ne 0) { throw '后端依赖安装失败' }
        & $pythonExe -m pip install -e . --no-deps
        if ($LASTEXITCODE -ne 0) { throw '后端安装失败' }
    }
    & $pythonExe -m alembic upgrade head
    if ($LASTEXITCODE -ne 0) { throw '数据库迁移失败' }
    & $pythonExe -m app.cli seed-demo
    if ($LASTEXITCODE -ne 0) { throw '演示数据导入失败' }
} finally { Pop-Location }
if ($InstallDependencies -or -not (Test-Path -LiteralPath (Join-Path $frontendRoot 'node_modules'))) {
    Push-Location $frontendRoot
    try {
        & npm ci --cache (Join-Path $workRoot 'npm-cache')
        if ($LASTEXITCODE -ne 0) { throw '前端安装失败' }
    } finally { Pop-Location }
}
$nodeExe = (Get-Command node -ErrorAction Stop).Source
$viteScript = Join-Path $frontendRoot 'node_modules\vite\bin\vite.js'
# 指南检索服务（backend/modules/pdf检索）需要 chromadb/kuzu/transformers 等依赖；
# 依次尝试 RAG_PYTHON 环境变量、已知依赖环境、后端解释器。
$ragRoot = Join-Path $projectRoot 'backend\modules\pdf检索'
$ragCandidates = @($env:RAG_PYTHON, 'C:\D\codeEnvironment\pyhonEnv\python3.12.8\python.exe', $pythonExe)
$ragPython = $null
foreach ($candidate in $ragCandidates) {
    if (-not $candidate -or -not (Test-Path -LiteralPath $candidate)) { continue }
    & $candidate -c "import chromadb, kuzu, transformers" 2>$null
    if ($LASTEXITCODE -eq 0) { $ragPython = $candidate; break }
}
$ragEnabled = [bool]$ragPython -and (Test-Path -LiteralPath (Join-Path $ragRoot 'api.py'))
$started = @()
$nonce = [guid]::NewGuid().ToString('N')
try {
    $started += Start-Process -FilePath $pythonExe -ArgumentList '-m','app.dev_runner','api','--pid-file','../work/api-process.json','--nonce',$nonce -WorkingDirectory $backendRoot -WindowStyle Hidden -PassThru -RedirectStandardOutput (Join-Path $workRoot 'api.stdout.log') -RedirectStandardError (Join-Path $workRoot 'api.stderr.log')
    $started += Start-Process -FilePath $pythonExe -ArgumentList '-m','app.dev_runner','worker','--pid-file','../work/worker-process.json','--nonce',$nonce -WorkingDirectory $backendRoot -WindowStyle Hidden -PassThru -RedirectStandardOutput (Join-Path $workRoot 'worker.stdout.log') -RedirectStandardError (Join-Path $workRoot 'worker.stderr.log')
    $started += Start-Process -FilePath $nodeExe -ArgumentList ('"' + $viteScript + '"'),'--host','127.0.0.1','--port','5173','--strictPort' -WorkingDirectory $frontendRoot -WindowStyle Hidden -PassThru -RedirectStandardOutput (Join-Path $workRoot 'frontend.stdout.log') -RedirectStandardError (Join-Path $workRoot 'frontend.stderr.log')
    if ($ragEnabled) {
        $started += Start-Process -FilePath $ragPython -ArgumentList '-m','uvicorn','api:app','--host','127.0.0.1','--port','8077' -WorkingDirectory $ragRoot -WindowStyle Hidden -PassThru -RedirectStandardOutput (Join-Path $workRoot 'rag.stdout.log') -RedirectStandardError (Join-Path $workRoot 'rag.stderr.log')
    }
    # 冷启动可能 >2s 才写出 pid 文件，轮询等待，避免误判。
    $deadline = (Get-Date).AddSeconds(40)
    while ((Get-Date) -lt $deadline) {
        if ((Test-Path -LiteralPath (Join-Path $workRoot 'api-process.json')) -and (Test-Path -LiteralPath (Join-Path $workRoot 'worker-process.json'))) { break }
        Start-Sleep -Milliseconds 500
    }
    foreach ($mode in @('api','worker')) {
        $statePath = Join-Path $workRoot ($mode + '-process.json')
        if (-not (Test-Path -LiteralPath $statePath)) { throw "服务 $mode 未在 40 秒内写出状态，请查看 work/ 日志并运行 stop-dev.ps1。" }
        $actualState = Get-Content -LiteralPath $statePath -Raw | ConvertFrom-Json
        if ($actualState.nonce -ne $nonce) { throw '启动状态与本次会话不匹配。' }
        $started += Get-Process -Id $actualState.pid
    }
    $ownedProcesses = @($started | ForEach-Object { @{ id = $_.Id; startTime = $_.StartTime.ToUniversalTime().ToString('o'); path = $_.Path } })
    $ownedProcesses | ConvertTo-Json -Depth 3 | Set-Content -LiteralPath $pidPath -Encoding utf8
    foreach ($process in $started) { if ($process.HasExited) { throw '服务启动失败，请查看 work/ 中对应日志并运行 stop-dev.ps1。' } }
    function Wait-Ready([scriptblock]$probe, [int]$seconds = 30) {
        $deadline = (Get-Date).AddSeconds($seconds)
        while ($true) {
            try { & $probe; return $true } catch { if ((Get-Date) -ge $deadline) { return $false }; Start-Sleep -Seconds 1 }
        }
    }
    if (-not (Wait-Ready { Invoke-RestMethod -Uri 'http://127.0.0.1:8000/api/health/ready' -TimeoutSec 5 | Out-Null })) {
        throw 'API 未在 30 秒内就绪。'
    }
    if (-not (Wait-Ready { Invoke-WebRequest -Uri 'http://127.0.0.1:5173' -TimeoutSec 5 | Out-Null })) {
        throw '前端未在 30 秒内就绪。'
    }
    if ($ragEnabled) {
        if (Wait-Ready { Invoke-RestMethod -Uri 'http://127.0.0.1:8077/health' -TimeoutSec 5 | Out-Null } 30) {
            Write-Output '指南检索服务已就绪：http://127.0.0.1:8077/'
        } else {
            Write-Output '指南检索服务暂未就绪（首次检索时才加载 bge-m3）。'
        }
    }
    Write-Output '测试页面：http://127.0.0.1:5173；账号 doctor，密码 demo-change-me。'
    if ($ragEnabled) { Write-Output '指南检索服务：http://127.0.0.1:8077/（控制台 /）。' }
    Write-Output '服务日志在 work/；停止服务请运行 scripts/stop-dev.ps1。'
} catch {
    foreach ($process in $started) { if (-not $process.HasExited) { Stop-Process -Id $process.Id -ErrorAction SilentlyContinue } }
    throw
}
