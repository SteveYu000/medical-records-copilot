# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

$Root = 'C:\apps\medical-records-copilot\end-api'
$Work = Join-Path $Root 'work'

foreach ($name in @('api', 'worker', 'rag')) {
    $pidFile = Join-Path $Work "$name.pid"
    if (Test-Path -LiteralPath $pidFile) {
        $old = Get-Content -LiteralPath $pidFile -ErrorAction SilentlyContinue
        if ($old) {
            Stop-Process -Id $old -Force -ErrorAction SilentlyContinue
            Write-Output "$name stopped (pid $old)"
        }
        Remove-Item -LiteralPath $pidFile -Force -ErrorAction SilentlyContinue
    }
}

$Nginx = Join-Path $Root 'tools\nginx\nginx.exe'
if (Test-Path -LiteralPath $Nginx) {
    & $Nginx -p (Join-Path $Root 'tools\nginx') -c (Join-Path $Root 'deploy\nginx.conf') -s stop 2>$null
    Write-Output 'nginx stopped'
}
