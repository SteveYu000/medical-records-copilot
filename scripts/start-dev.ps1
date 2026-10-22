# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

param([switch]$InstallDependencies, [switch]$Restart, [switch]$Debug)
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'dev-processes.ps1')
$projectRoot = [System.IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..'))
$backendRoot = Join-Path $projectRoot 'backend'
$frontendRoot = Join-Path $projectRoot 'frontend'
$pythonExe = Join-Path $projectRoot '.venv\Scripts\python.exe'
$workRoot = Join-Path $projectRoot 'work'
$pidPath = Join-Path $workRoot 'dev-pids.json'
if ($Restart) { & (Join-Path $PSScriptRoot 'stop-dev.ps1') -Recover }
if (-not (Test-Path -LiteralPath $pythonExe)) { throw '请先按 README 建立 .venv 并安装依赖。' }
if (Test-Path -LiteralPath $pidPath) { throw '已有启动记录，请使用 scripts/start-dev.ps1 -Restart 重启。' }
function Assert-DevPortsAvailable([int[]]$Ports) {
    $occupied = @(Get-NetTCPConnection -State Listen -ErrorAction Stop | Where-Object { $_.LocalPort -in $Ports })
    if ($occupied.Count) {
        $details = ($occupied | Select-Object LocalPort,OwningProcess -Unique | ForEach-Object { "端口 $($_.LocalPort)（PID $($_.OwningProcess)）" }) -join '、'
        throw "$details 已被占用。请运行 scripts/start-dev.ps1 -Restart；若仍占用，请检查该 PID 是否属于其他项目。"
    }
}
Assert-DevPortsAvailable @(8000,5173)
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
& $nodeExe (Join-Path $projectRoot 'frontend/scripts/generate-third-party-notices.mjs')
if ($LASTEXITCODE -ne 0) { throw '第三方许可证声明生成失败' }
& $nodeExe (Join-Path $projectRoot 'scripts/package-source.mjs')
if ($LASTEXITCODE -ne 0) { throw '对应源码归档生成失败' }
$viteScript = Join-Path $frontendRoot 'node_modules\vite\bin\vite.js'
# 指南检索服务（backend/app/modules/pdf检索）需要 chromadb/kuzu/transformers 等依赖；
# 依次尝试 RAG_PYTHON 环境变量、已知依赖环境、后端解释器。
$ragRoot = Join-Path $projectRoot 'backend\app\modules\pdf检索'
$ragCandidates = @($env:RAG_PYTHON, 'C:\D\codeEnvironment\pyhonEnv\python3.12.8\python.exe', $pythonExe)
$ragPython = $null
foreach ($candidate in $ragCandidates) {
    if (-not $candidate -or -not (Test-Path -LiteralPath $candidate)) { continue }
    & $candidate -c "import chromadb, kuzu, transformers" 2>$null
    if ($LASTEXITCODE -eq 0) { $ragPython = $candidate; break }
}
$ragEnabled = [bool]$ragPython -and (Test-Path -LiteralPath (Join-Path $ragRoot 'api.py'))
if ($ragEnabled) { Assert-DevPortsAvailable @(8077) }
$started = @()
$pidFileWritten = $false
$nonce = [guid]::NewGuid().ToString('N')
try {
    $apiArgs = @('-m','app.dev_runner','api','--pid-file','../work/api-process.json','--nonce',$nonce)
    if ($Debug) { $apiArgs += '--debug' }
    $started += Start-Process -FilePath $pythonExe -ArgumentList $apiArgs -WorkingDirectory $backendRoot -WindowStyle Hidden -PassThru -RedirectStandardOutput (Join-Path $workRoot 'api.stdout.log') -RedirectStandardError (Join-Path $workRoot 'api.stderr.log')
    $started += Start-Process -FilePath $pythonExe -ArgumentList '-m','app.dev_runner','worker','--pid-file','../work/worker-process.json','--nonce',$nonce -WorkingDirectory $backendRoot -WindowStyle Hidden -PassThru -RedirectStandardOutput (Join-Path $workRoot 'worker.stdout.log') -RedirectStandardError (Join-Path $workRoot 'worker.stderr.log')
    $started += Start-Process -FilePath $nodeExe -ArgumentList ('"' + $viteScript + '"'),'--host','127.0.0.1','--port','5173','--strictPort' -WorkingDirectory $frontendRoot -WindowStyle Hidden -PassThru -RedirectStandardOutput (Join-Path $workRoot 'frontend.stdout.log') -RedirectStandardError (Join-Path $workRoot 'frontend.stderr.log')
    if ($ragEnabled) {
        $started += Start-Process -FilePath $ragPython -ArgumentList '-m','uvicorn','api:app','--app-dir',('"' + $ragRoot + '"'),'--host','127.0.0.1','--port','8077' -WorkingDirectory $ragRoot -WindowStyle Hidden -PassThru -RedirectStandardOutput (Join-Path $workRoot 'rag.stdout.log') -RedirectStandardError (Join-Path $workRoot 'rag.stderr.log')
    }
    $processDeadline = (Get-Date).AddSeconds(40)
    foreach ($mode in @('api','worker')) {
        $statePath = Join-Path $workRoot ($mode + '-process.json')
        while ($true) {
            $actualState = $null
            if (Test-Path -LiteralPath $statePath) {
                try { $actualState = Get-Content -LiteralPath $statePath -Raw | ConvertFrom-Json } catch { }
            }
            if ($actualState -and $actualState.nonce -eq $nonce) {
                $actual = Get-Process -Id $actualState.pid -ErrorAction SilentlyContinue
                if ($null -eq $actual) { throw "$mode 进程启动后已退出，请查看 work/$mode.stderr.log。" }
                $started += $actual
                break
            }
            if ((Get-Date) -ge $processDeadline) { throw "$mode 进程未在 40 秒内登记本次启动状态，请查看 work/$mode.stderr.log。" }
            Start-Sleep -Milliseconds 200
        }
    }
    $ownedProcesses = @($started | ForEach-Object { @{ id = $_.Id; startTime = $_.StartTime.ToUniversalTime().ToString('o'); path = $_.Path } })
    $ownedProcesses | ConvertTo-Json -Depth 3 | Set-Content -LiteralPath $pidPath -Encoding utf8
    $pidFileWritten = $true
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
    $startupError = $_
    try {
        $snapshot = @(Get-CimInstance Win32_Process -ErrorAction Stop)
        $children = @(Select-DevProcessTree -Processes $snapshot -RootIds @($started | ForEach-Object { $_.Id }))
        Stop-DevProcessRecords -Records @(ConvertTo-DevProcessRecords -Processes $children)
    } catch { Write-Warning '启动失败后的进程清理未完成，请运行 scripts/stop-dev.ps1 -Recover。' }
    if ($pidFileWritten -and (Test-Path -LiteralPath $pidPath)) { Remove-Item -LiteralPath $pidPath }
    throw $startupError
}
