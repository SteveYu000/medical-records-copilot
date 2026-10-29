# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

function Assert-DevBackendImports {
    param([string]$PythonExe, [string]$BackendRoot)
    Push-Location $BackendRoot
    try {
        $diagnostic = & $PythonExe -X utf8 -c 'import app.main; import app.modules.reasonableness.scheduler' 2>&1
        if ($LASTEXITCODE -ne 0) {
            $details = ($diagnostic | Select-Object -Last 8 | Out-String).Trim()
            throw "后端导入检查失败。请运行 scripts/start-dev.ps1 -InstallDependencies（已有服务加 -Restart）补齐依赖。`n$details"
        }
    } finally { Pop-Location }
}

function Assert-DevServicesRunning {
    param([object[]]$Services)
    foreach ($service in $Services) {
        $service.process.Refresh()
        if ($service.process.HasExited) {
            $details = (Get-Content -LiteralPath $service.logPath -Tail 8 -ErrorAction SilentlyContinue) -join "`n"
            throw "$($service.name) 进程已退出。请查看 $($service.logPath)。`n$details"
        }
    }
}

function Wait-DevServiceReady {
    param(
        [string]$Name,
        [scriptblock]$Probe,
        [object[]]$Services,
        [string]$LogPath,
        [ValidateRange(1, 3600)][int]$Seconds = 30,
        [ValidateRange(1, 5000)][int]$PollMilliseconds = 500
    )
    $timer = [System.Diagnostics.Stopwatch]::StartNew()
    while ($true) {
        Assert-DevServicesRunning -Services $Services
        $succeeded = $false
        try { & $Probe | Out-Null; $succeeded = $true } catch { $lastProbeError = $_.Exception.Message }
        Assert-DevServicesRunning -Services $Services
        if ($succeeded) { return }
        if ($timer.Elapsed.TotalSeconds -ge $Seconds) {
            throw "$Name 未在 $Seconds 秒内就绪。最近探测错误：$lastProbeError。请查看 $LogPath。"
        }
        Start-Sleep -Milliseconds $PollMilliseconds
    }
}
