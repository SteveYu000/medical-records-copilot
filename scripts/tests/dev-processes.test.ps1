# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot '..\dev-processes.ps1')
$fixtureRoot = 'C:\dev fixtures\medical-records-copilot'
$fixturePython = Join-Path $fixtureRoot '.venv\Scripts\python.exe'
$fixtureVite = Join-Path $fixtureRoot 'frontend\node_modules\vite\bin\vite.js'
$fixtureRag = Join-Path $fixtureRoot 'backend\app\modules\pdf检索'
$fixtureTime = [datetime]'2026-10-15T00:00:00.1234567Z'
$fixtureNonce = '1234567890abcdef1234567890abcdef'
function New-FixtureProcess($Id, $Parent, $Path, $Command, $Seconds) {
    [pscustomobject]@{ ProcessId=$Id; ParentProcessId=$Parent; ExecutablePath=$Path; CommandLine=$Command
        Name=[System.IO.Path]::GetFileName($Path); CreationDate=$fixtureTime.AddSeconds($Seconds) }
}
$fixtureProcesses = @(
    (New-FixtureProcess 10 1 $fixturePython ('"' + $fixturePython + '" -m app.dev_runner api') 10),
    (New-FixtureProcess 11 10 'C:\Python\python.exe' 'python -m app.dev_runner api' 11),
    (New-FixtureProcess 12 11 'C:\Python\python.exe' 'python spawned-child' 12),
    (New-FixtureProcess 20 1 'C:\Node\node.exe' ('node "' + $fixtureVite + '" --port 5173') 20),
    (New-FixtureProcess 21 20 'C:\tools\esbuild.exe' 'esbuild --service' 21),
    (New-FixtureProcess 30 1 'C:\other\.venv\Scripts\python.exe' 'python -m app.dev_runner api' 30),
    (New-FixtureProcess 31 1 'C:\Node\node.exe' 'node C:\other\node_modules\vite\bin\vite.js' 31),
    (New-FixtureProcess 32 1 $fixturePython 'python -m notebook' 32),
    (New-FixtureProcess 33 10 'C:\unrelated\worker.exe' 'an older process with a reused parent PID' 1),
    (New-FixtureProcess 40 1 'C:\Python\python.exe' ('python -m uvicorn api:app --app-dir "' + $fixtureRag + '" --port 8077') 40),
    (New-FixtureProcess 41 1 'C:\Python\python.exe' 'python -m uvicorn api:app --app-dir C:\other --port 8077' 41),
    (New-FixtureProcess 50 999 'C:\Python\python.exe' ('python -m app.dev_runner worker --nonce ' + $fixtureNonce) 50),
    (New-FixtureProcess 51 999 'C:\Python\python.exe' ('python -m app.dev_runner worker --nonce ' + $fixtureNonce) 51)
)
$fixtureStates = @(
    [pscustomobject]@{ mode='worker'; pid=50; nonce=$fixtureNonce },
    [pscustomobject]@{ mode='api'; pid=51; nonce=$fixtureNonce }
)
$actualIds = @(Find-ProjectDevProcesses -ProjectRoot $fixtureRoot -Processes $fixtureProcesses -RecoveryStates $fixtureStates |
    ForEach-Object { $_.ProcessId } | Sort-Object)
if (($actualIds -join ',') -ne '10,11,12,20,21,40,50') { throw ('错误的项目进程范围：' + ($actualIds -join ',')) }
$actual = [pscustomobject]@{ Id=10; Path=$fixturePython; StartTime=$fixtureTime }
$record = [pscustomobject]@{ id=10; path=$fixturePython; startTime=$fixtureTime.ToUniversalTime().ToString('o') }
if (-not (Test-DevProcessIdentity $actual $record)) { throw '正确进程身份未匹配' }
$roundTripped = $record | ConvertTo-Json | ConvertFrom-Json
if (-not (Test-DevProcessIdentity $actual $roundTripped)) { throw 'JSON 日期对象往返后身份未匹配' }
$roundTripped.startTime = [datetimeoffset]$fixtureTime
if (-not (Test-DevProcessIdentity $actual $roundTripped)) { throw '带时区日期对象身份未匹配' }
$record.startTime = $fixtureTime.AddSeconds(-1).ToUniversalTime().ToString('o')
if (Test-DevProcessIdentity $actual $record) { throw '复用 PID 的进程不应匹配' }
$record.startTime = $fixtureTime.ToUniversalTime().ToString('o'); $record.path = 'C:\other\python.exe'
if (Test-DevProcessIdentity $actual $record) { throw '其他路径的进程不应匹配' }
if (Test-DevProcessIdentity $null $record) { throw '已退出的进程不应匹配' }
Write-Output '通过：项目进程树、独立项目排除、启动 nonce 恢复、JSON 日期对象、PID 复用及路径检查。'
