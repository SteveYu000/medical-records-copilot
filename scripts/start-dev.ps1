# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

param([switch]$InstallDependencies, [switch]$Restart, [switch]$Debug)
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'dev-processes.ps1')
. (Join-Path $PSScriptRoot 'dev-retrieval.ps1')
. (Join-Path $PSScriptRoot 'dev-readiness.ps1')
$projectRoot = [System.IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..'))
$backendRoot = Join-Path $projectRoot 'backend'
$frontendRoot = Join-Path $projectRoot 'frontend'
$pythonExe = Join-Path $projectRoot '.venv\Scripts\python.exe'
$workRoot = Join-Path $projectRoot 'work'
$pidPath = Join-Path $workRoot 'dev-pids.json'
if (-not (Test-Path -LiteralPath $pythonExe)) { throw '请先按 README 建立 .venv 并安装依赖。' }
if ((Test-Path -LiteralPath $pidPath) -and -not $Restart) { throw '已有启动记录，请使用 scripts/start-dev.ps1 -Restart 重启。' }
function Assert-DevPortsAvailable([int[]]$Ports) {
    $occupied = @(Get-NetTCPConnection -State Listen -ErrorAction Stop | Where-Object { $_.LocalPort -in $Ports })
    if ($occupied.Count) {
        $details = ($occupied | Select-Object LocalPort,OwningProcess -Unique | ForEach-Object { "端口 $($_.LocalPort)（PID $($_.OwningProcess)）" }) -join '、'
        throw "$details 已被占用。请运行 scripts/start-dev.ps1 -Restart；若仍占用，请检查该 PID 是否属于其他项目。"
    }
}
New-Item -ItemType Directory -Path $workRoot -Force | Out-Null
if (-not (Test-Path -LiteralPath (Join-Path $backendRoot '.env'))) {
    Copy-Item -LiteralPath (Join-Path $backendRoot '.env.example') -Destination (Join-Path $backendRoot '.env')
}
Set-LocalRetrievalUrl -EnvPath (Join-Path $backendRoot '.env')
# Catch missing imports before preparing retrieval or stopping existing services.
# Dependency installation needs stopped services to release Windows native modules.
if (-not $InstallDependencies) {
    Assert-DevBackendImports -PythonExe $pythonExe -BackendRoot $backendRoot
}
# Prepare dependencies and the index before stopping any running development services.
$ragRoot = Join-Path $projectRoot 'backend\app\modules\pdf检索'
$previousHfHome = $env:HF_HOME
$previousDisableXet = $env:HF_HUB_DISABLE_XET
$previousEmbeddingProvider = $env:RAG_EMBEDDING_PROVIDER
try {
    $ragPython = Initialize-DevRetrieval -ProjectRoot $projectRoot -BackendPython $pythonExe -InstallDependencies:$InstallDependencies
} finally {
    $env:HF_HOME = $previousHfHome
    $env:HF_HUB_DISABLE_XET = $previousDisableXet
    $env:RAG_EMBEDDING_PROVIDER = $previousEmbeddingProvider
}
if ($Restart) { & (Join-Path $PSScriptRoot 'stop-dev.ps1') -Recover }
Assert-DevPortsAvailable @(8000,5173,8077)
Push-Location $backendRoot
try {
    if ($InstallDependencies) {
        & $pythonExe -m pip install -r requirements.lock
        if ($LASTEXITCODE -ne 0) { throw '后端依赖安装失败' }
        & $pythonExe -m pip install -e . --no-deps
        if ($LASTEXITCODE -ne 0) { throw '后端安装失败' }
        Assert-DevBackendImports -PythonExe $pythonExe -BackendRoot $backendRoot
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
& $nodeExe (Join-Path $projectRoot 'frontend/scripts/generate-third-party-notices.mjs')
if ($LASTEXITCODE -ne 0) { throw '第三方许可证声明生成失败' }
& $nodeExe (Join-Path $projectRoot 'scripts/package-source.mjs')
if ($LASTEXITCODE -ne 0) { throw '对应源码归档生成失败' }
$viteScript = Join-Path $frontendRoot 'node_modules\vite\bin\vite.js'
$started = @()
$services = @()
$pidFileWritten = $false
$nonce = [guid]::NewGuid().ToString('N')
$previousRetrievalUrl = $env:PDF_RETRIEVAL_URL
$env:PDF_RETRIEVAL_URL = 'http://127.0.0.1:8077'
if (-not $env:HF_HOME) { $env:HF_HOME = Join-Path $projectRoot 'work\huggingface' }
if (-not $env:HF_HUB_DISABLE_XET) { $env:HF_HUB_DISABLE_XET = '1' }
if (-not $env:RAG_EMBEDDING_PROVIDER) { $env:RAG_EMBEDDING_PROVIDER = 'local' }
try {
    $apiArgs = @('-m','app.dev_runner','api','--pid-file','../work/api-process.json','--nonce',$nonce)
    if ($Debug) { $apiArgs += '--debug' }
    $started += Start-Process -FilePath $pythonExe -ArgumentList $apiArgs -WorkingDirectory $backendRoot -WindowStyle Hidden -PassThru -RedirectStandardOutput (Join-Path $workRoot 'api.stdout.log') -RedirectStandardError (Join-Path $workRoot 'api.stderr.log')
    $services += @{ name = 'API'; process = $started[-1]; logPath = Join-Path $workRoot 'api.stderr.log' }
    $started += Start-Process -FilePath $pythonExe -ArgumentList '-m','app.dev_runner','worker','--pid-file','../work/worker-process.json','--nonce',$nonce -WorkingDirectory $backendRoot -WindowStyle Hidden -PassThru -RedirectStandardOutput (Join-Path $workRoot 'worker.stdout.log') -RedirectStandardError (Join-Path $workRoot 'worker.stderr.log')
    $services += @{ name = 'Worker'; process = $started[-1]; logPath = Join-Path $workRoot 'worker.stderr.log' }
    $started += Start-Process -FilePath $nodeExe -ArgumentList ('"' + $viteScript + '"'),'--host','127.0.0.1','--port','5173','--strictPort' -WorkingDirectory $frontendRoot -WindowStyle Hidden -PassThru -RedirectStandardOutput (Join-Path $workRoot 'frontend.stdout.log') -RedirectStandardError (Join-Path $workRoot 'frontend.stderr.log')
    $services += @{ name = '前端'; process = $started[-1]; logPath = Join-Path $workRoot 'frontend.stderr.log' }
    $started += Start-Process -FilePath $ragPython -ArgumentList '-m','uvicorn','api:app','--app-dir',('"' + $ragRoot + '"'),'--host','127.0.0.1','--port','8077' -WorkingDirectory $ragRoot -WindowStyle Hidden -PassThru -RedirectStandardOutput (Join-Path $workRoot 'rag.stdout.log') -RedirectStandardError (Join-Path $workRoot 'rag.stderr.log')
    $services += @{ name = '指南检索'; process = $started[-1]; logPath = Join-Path $workRoot 'rag.stderr.log' }
    $processDeadline = (Get-Date).AddSeconds(40)
    foreach ($mode in @('api','worker')) {
        $statePath = Join-Path $workRoot ($mode + '-process.json')
        while ($true) {
            Assert-DevServicesRunning -Services $services
            $actualState = $null
            if (Test-Path -LiteralPath $statePath) {
                try { $actualState = Get-Content -LiteralPath $statePath -Raw | ConvertFrom-Json } catch { }
            }
            if ($actualState -and $actualState.nonce -eq $nonce) {
                $actual = Get-Process -Id $actualState.pid -ErrorAction SilentlyContinue
                if ($null -eq $actual) { throw "$mode 进程启动后已退出，请查看 work/$mode.stderr.log。" }
                $started += $actual
                $services += @{ name = $mode; process = $actual; logPath = Join-Path $workRoot ($mode + '.stderr.log') }
                break
            }
            if ((Get-Date) -ge $processDeadline) { throw "$mode 进程未在 40 秒内登记本次启动状态，请查看 work/$mode.stderr.log。" }
            Start-Sleep -Milliseconds 200
        }
    }
    $ownedProcesses = @($started | ForEach-Object { @{ id = $_.Id; startTime = $_.StartTime.ToUniversalTime().ToString('o'); path = $_.Path } })
    $ownedProcesses | ConvertTo-Json -Depth 3 | Set-Content -LiteralPath $pidPath -Encoding utf8
    $pidFileWritten = $true
    Wait-DevServiceReady -Name 'API' -Services $services -LogPath (Join-Path $workRoot 'api.stderr.log') -Probe {
        Invoke-RestMethod -Uri 'http://127.0.0.1:8000/api/health/ready' -TimeoutSec 5 | Out-Null
    }
    Wait-DevServiceReady -Name '前端' -Services $services -LogPath (Join-Path $workRoot 'frontend.stderr.log') -Probe {
        Invoke-WebRequest -Uri 'http://127.0.0.1:5173' -TimeoutSec 5 | Out-Null
    }
    Wait-DevServiceReady -Name '指南检索服务' -Services $services -LogPath (Join-Path $workRoot 'rag.stderr.log') -Probe {
        Invoke-RestMethod -Uri 'http://127.0.0.1:8077/health' -TimeoutSec 5 | Out-Null
    }
    Wait-DevServiceReady -Name '指南检索启动验证' -Services $services -LogPath (Join-Path $workRoot 'rag.stderr.log') -Seconds 180 -Probe {
        $result = Invoke-RestMethod -Method Post -Uri 'http://127.0.0.1:8077/search' -ContentType 'application/json' `
            -Body ([System.Text.Encoding]::UTF8.GetBytes('{"query":"病历书写","topk":1}')) -TimeoutSec 120
        if (-not $result.count) { throw '指南索引没有返回结果。' }
    }
    # A virtualenv launcher may spawn the base interpreter; track that process too,
    # so ordinary stop-dev.ps1 also releases the retrieval port.
    $snapshot = @(Get-CimInstance Win32_Process -ErrorAction Stop)
    $serviceTree = @(Select-DevProcessTree -Processes $snapshot -RootIds @($started | ForEach-Object { $_.Id }))
    @(ConvertTo-DevProcessRecords -Processes $serviceTree) | ConvertTo-Json -Depth 3 |
        Set-Content -LiteralPath $pidPath -Encoding utf8
    Write-Output '测试页面：http://127.0.0.1:5173；账号 doctor，密码 demo-change-me。'
    Write-Output '指南检索服务：http://127.0.0.1:8077/（已验证检索可用）。'
    Write-Output '服务日志在 work/；停止服务请运行 scripts/stop-dev.ps1。'
} catch {
    $startupError = $_
    try {
        $snapshot = @(Get-CimInstance Win32_Process -ErrorAction Stop)
        $children = @(Select-DevProcessTree -Processes $snapshot -RootIds @($started | ForEach-Object { $_.Id }))
        Stop-DevProcessRecords -Records @(ConvertTo-DevProcessRecords -Processes $children)
    } catch { Write-Warning '启动失败后的进程清理未完成，请运行 scripts/stop-dev.ps1 -Recover。' }
    if ($pidFileWritten -and (Test-Path -LiteralPath $pidPath)) { Remove-Item -LiteralPath $pidPath }
    throw $startupError
} finally {
    $env:PDF_RETRIEVAL_URL = $previousRetrievalUrl
    $env:HF_HOME = $previousHfHome
    $env:HF_HUB_DISABLE_XET = $previousDisableXet
    $env:RAG_EMBEDDING_PROVIDER = $previousEmbeddingProvider
}
