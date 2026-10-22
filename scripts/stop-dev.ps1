# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

param([switch]$Recover)
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'dev-processes.ps1')
$projectRoot = [System.IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..'))
$pidPath = Join-Path $projectRoot 'work\dev-pids.json'
$ownedProcesses = @()
if (Test-Path -LiteralPath $pidPath) {
    try { $ownedProcesses += @(Get-Content -LiteralPath $pidPath -Raw | ConvertFrom-Json) }
    catch {
        if (-not $Recover) { throw '启动记录损坏，请使用 scripts/stop-dev.ps1 -Recover 恢复停止。' }
        Write-Verbose '启动记录损坏，改用项目路径与启动 nonce 定位开发服务。'
    }
}
if ($Recover) {
    $snapshot = @(Get-CimInstance Win32_Process -ErrorAction Stop)
    $discovered = @(Find-ProjectDevProcesses -ProjectRoot $projectRoot -Processes $snapshot -RecoveryStates @(Get-DevRecoveryStates $projectRoot))
    $ownedProcesses += @(ConvertTo-DevProcessRecords -Processes $discovered)
}
if (-not $ownedProcesses.Count) {
    if (Test-Path -LiteralPath $pidPath) { Remove-Item -LiteralPath $pidPath }
    Write-Output '没有找到本项目的开发服务。'
    return
}
Stop-DevProcessRecords -Records $ownedProcesses
if (Test-Path -LiteralPath $pidPath) { Remove-Item -LiteralPath $pidPath }
Write-Output '已停止本项目的开发服务。'
