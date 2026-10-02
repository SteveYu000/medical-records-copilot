$ErrorActionPreference = 'Stop'
$projectRoot = [System.IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..'))
$pidPath = Join-Path $projectRoot 'work\dev-pids.json'
if (-not (Test-Path -LiteralPath $pidPath)) { Write-Output '没有本脚本启动的服务。'; return }
$ownedProcesses = Get-Content -LiteralPath $pidPath -Raw | ConvertFrom-Json
foreach ($record in $ownedProcesses) {
    $process = Get-Process -Id $record.id -ErrorAction SilentlyContinue
    if ($null -ne $process -and $process.Path -eq $record.path -and $process.StartTime.ToUniversalTime().ToString('o') -eq $record.startTime) {
        # Both launcher and actual interpreter were recorded with a per-launch nonce by start-dev.
        # A killed Worker is recovered through its expiring database task lease.
        Stop-Process -Id $process.Id
    }
}
Remove-Item -LiteralPath $pidPath
Write-Output '已停止本脚本记录的服务。'
