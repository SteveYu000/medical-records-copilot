# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

$ErrorActionPreference = 'Stop'
$Root = 'C:\apps\medical-records-copilot\end-api'
$Py = Join-Path $Root '.venv\Scripts\python.exe'
$Work = Join-Path $Root 'work'
New-Item -ItemType Directory -Path $Work -Force | Out-Null

$RagDir = Get-ChildItem -LiteralPath (Join-Path $Root 'backend\app\modules') -Directory |
    Where-Object {
        (Test-Path -LiteralPath (Join-Path $_.FullName 'api.py')) -and
        (Test-Path -LiteralPath (Join-Path $_.FullName 'requirements.txt'))
    } | Select-Object -First 1
if (-not $RagDir) { throw 'RAG module not found' }

function Start-Svc([string]$Name, [string[]]$Arguments, [string]$Cwd) {
    $pidFile = Join-Path $Work "$Name.pid"
    if (Test-Path -LiteralPath $pidFile) {
        $old = Get-Content -LiteralPath $pidFile -ErrorAction SilentlyContinue
        if ($old -and (Get-Process -Id $old -ErrorAction SilentlyContinue)) {
            Write-Output "$Name already running (pid $old)"
            return
        }
    }
    $p = Start-Process -FilePath $Py -ArgumentList $Arguments -WorkingDirectory $Cwd -WindowStyle Hidden -PassThru `
        -RedirectStandardOutput (Join-Path $Work "$Name.stdout.log") `
        -RedirectStandardError (Join-Path $Work "$Name.stderr.log")
    $p.Id | Set-Content -LiteralPath $pidFile -Encoding ascii
    Write-Output "$Name started (pid $($p.Id))"
}

Start-Svc 'rag' @(
    '-m', 'uvicorn', 'api:app',
    '--app-dir', $RagDir.FullName,
    '--host', '127.0.0.1', '--port', '8077'
) $RagDir.FullName

Start-Svc 'api' @(
    '-m', 'uvicorn', 'app.main:app',
    '--host', '127.0.0.1', '--port', '8000'
) (Join-Path $Root 'backend')

Start-Svc 'worker' @('-m', 'app.cli', 'worker') (Join-Path $Root 'backend')

$Nginx = Join-Path $Root 'tools\nginx\nginx.exe'
if (Test-Path -LiteralPath $Nginx) {
    $nginxRunning = Get-Process nginx -ErrorAction SilentlyContinue
    if (-not $nginxRunning) {
        Start-Process -FilePath $Nginx `
            -ArgumentList '-p', (Join-Path $Root 'tools\nginx'), '-c', (Join-Path $Root 'deploy\nginx.conf') `
            -WorkingDirectory (Join-Path $Root 'tools\nginx') -WindowStyle Hidden
        Write-Output 'nginx started'
    } else {
        Write-Output 'nginx already running'
    }
}

for ($i = 0; $i -lt 30; $i++) {
    try {
        $r = Invoke-RestMethod -Uri 'http://127.0.0.1:8000/api/health/ready' -TimeoutSec 2
        if ($r.ok) { Write-Output 'api ready'; break }
    } catch { }
    Start-Sleep -Seconds 2
}
