# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot '..\dev-readiness.ps1')
$projectRoot = [System.IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..\..'))
$pythonExe = Join-Path $projectRoot '.venv\Scripts\python.exe'
$nodeExe = (Get-Command node -ErrorAction Stop).Source
$fixtureParent = Join-Path $projectRoot 'work'
$fixtureRoot = Join-Path $fixtureParent ('dev readiness ' + [guid]::NewGuid().ToString('N'))
$fixtureProcesses = @()
New-Item -ItemType Directory -Path (Join-Path $fixtureRoot 'app\modules\reasonableness') -Force | Out-Null
try {
    foreach ($file in @('app\__init__.py', 'app\modules\__init__.py', 'app\modules\reasonableness\__init__.py',
                         'app\modules\reasonableness\scheduler.py')) {
        [System.IO.File]::WriteAllText((Join-Path $fixtureRoot $file), '')
    }
    $mainPath = Join-Path $fixtureRoot 'app\main.py'
    [System.IO.File]::WriteAllText($mainPath, 'import missing_backend_dependency_fixture')
    $initialLocation = (Get-Location).Path
    $failureMessage = $null
    try { Assert-DevBackendImports -PythonExe $pythonExe -BackendRoot $fixtureRoot }
    catch { $failureMessage = $_.Exception.Message }
    if ($failureMessage -notlike '*missing_backend_dependency_fixture*' -or $failureMessage -notlike '*-InstallDependencies*') {
        throw "导入失败未显示缺失依赖及修复命令：$failureMessage"
    }
    if ((Get-Location).Path -ne $initialLocation) { throw '导入失败后未恢复工作目录。' }
    [System.IO.File]::WriteAllText($mainPath, '')
    Assert-DevBackendImports -PythonExe $pythonExe -BackendRoot $fixtureRoot

    $exitScript = Join-Path $fixtureRoot 'exit.cjs'
    $exitLog = Join-Path $fixtureRoot 'exit.stderr.log'
    [System.IO.File]::WriteAllText($exitScript, 'setTimeout(() => { console.error("fixture_worker_import_error"); process.exit(17) }, 200)')
    $exiting = Start-Process -FilePath $nodeExe -ArgumentList ('"' + $exitScript + '"') -WindowStyle Hidden -PassThru -RedirectStandardError $exitLog
    $fixtureProcesses += $exiting
    $timer = [System.Diagnostics.Stopwatch]::StartNew()
    $failureMessage = $null
    try {
        Wait-DevServiceReady -Name 'API' -Services @(@{ name='Worker'; process=$exiting; logPath=$exitLog }) `
            -LogPath 'api.stderr.log' -Seconds 10 -PollMilliseconds 30 -Probe { throw '尚未连接' }
    } catch { $failureMessage = $_.Exception.Message }
    if ($failureMessage -notlike '*Worker*进程已退出*fixture_worker_import_error*' -or $timer.Elapsed.TotalSeconds -ge 5) {
        throw "等待 API 时未及时报告 Worker 退出及日志：$failureMessage"
    }

    $liveScript = Join-Path $fixtureRoot 'live.cjs'
    $liveLog = Join-Path $fixtureRoot 'live.stderr.log'
    [System.IO.File]::WriteAllText($liveScript, 'setInterval(() => {}, 1000)')
    $running = Start-Process -FilePath $nodeExe -ArgumentList ('"' + $liveScript + '"') -WindowStyle Hidden -PassThru -RedirectStandardError $liveLog
    $fixtureProcesses += $running
    $services = @(@{ name='API'; process=$running; logPath=$liveLog })
    $script:probeAttempts = 0
    Wait-DevServiceReady -Name 'API' -Services $services -LogPath $liveLog -Seconds 5 -PollMilliseconds 10 -Probe {
        $script:probeAttempts++
        if ($script:probeAttempts -lt 2) { throw '服务正在初始化' }
    }
    if ($script:probeAttempts -ne 2) { throw '探测重试后未正常就绪。' }
    $failureMessage = $null
    try {
        Wait-DevServiceReady -Name 'API' -Services $services -LogPath $liveLog -Seconds 1 -PollMilliseconds 20 `
            -Probe { throw 'fixture_database_not_ready' }
    } catch { $failureMessage = $_.Exception.Message }
    if ($failureMessage -notlike '*API 未在 1 秒内就绪*fixture_database_not_ready*' -or $failureMessage -notlike "*$liveLog*") {
        throw "真正超时时未保留探测错误及日志位置：$failureMessage"
    }
    Write-Output '通过：依赖缺失诊断、导入成功、后台进程退出时立即失败、探测重试和超时原因。'
} finally {
    foreach ($process in $fixtureProcesses) {
        $process.Refresh()
        if (-not $process.HasExited) {
            Stop-Process -InputObject $process
            Wait-Process -InputObject $process -Timeout 5
        }
    }
    $resolvedFixture = [System.IO.Path]::GetFullPath($fixtureRoot)
    if ([System.IO.Path]::GetDirectoryName($resolvedFixture) -ne [System.IO.Path]::GetFullPath($fixtureParent)) {
        throw '拒绝清理测试目录范围外的路径。'
    }
    Remove-Item -LiteralPath $resolvedFixture -Recurse -Force
}
