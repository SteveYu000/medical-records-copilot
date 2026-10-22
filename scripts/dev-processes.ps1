# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

# Shared process discovery for this project's Windows development services.
function Select-DevProcessTree {
    param([object[]]$Processes, [int[]]$RootIds)
    $byId = @{}
    $selected = @{}
    foreach ($item in $Processes) { $byId[[int]$item.ProcessId] = $item }
    foreach ($rootId in $RootIds) {
        if ($byId.ContainsKey($rootId)) { $selected[$rootId] = $byId[$rootId] }
    }
    do {
        $changed = $false
        foreach ($item in $Processes) {
            $itemId = [int]$item.ProcessId
            $parentId = [int]$item.ParentProcessId
            if (-not $selected.ContainsKey($itemId) -and $selected.ContainsKey($parentId) -and
                [datetime]$item.CreationDate -ge [datetime]$selected[$parentId].CreationDate) {
                $selected[$itemId] = $item
                $changed = $true
            }
        }
    } while ($changed)
    return @($selected.Values)
}

function Find-ProjectDevProcesses {
    param([string]$ProjectRoot, [object[]]$Processes, [object[]]$RecoveryStates = @())
    $pythonPath = Join-Path $ProjectRoot '.venv\Scripts\python.exe'
    $vitePath = Join-Path $ProjectRoot 'frontend\node_modules\vite\bin\vite.js'
    $ragPath = Join-Path $ProjectRoot 'backend\app\modules\pdf检索'
    $roots = @()
    foreach ($item in $Processes) {
        $command = ([string]$item.CommandLine).Replace('/', '\')
        $executable = ([string]$item.ExecutablePath).Replace('/', '\')
        $pythonService = $executable -eq $pythonPath -and $command -match
            '(?:^|\s)-m\s+(?:app\.dev_runner\s+(?:api|worker)\b|app\.cli\s+worker\b|uvicorn\s+app\.main:app(?:\s|$))'
        $viteService = $item.Name -eq 'node.exe' -and $command.IndexOf($vitePath, [StringComparison]::OrdinalIgnoreCase) -ge 0
        $ragService = $item.Name -in @('python.exe', 'pythonw.exe') -and $command -match '(?:^|\s)-m\s+uvicorn\s+api:app(?:\s|$)' -and
            $command -match ('(?:^|\s)--app-dir\s+"?' + [regex]::Escape($ragPath) + '"?(?:\s|$)')
        if ($pythonService -or $viteService -or $ragService) { $roots += [int]$item.ProcessId; continue }
        # Recover an orphaned base interpreter only when the project PID file's
        # per-launch nonce and service mode still match its actual command line.
        foreach ($state in $RecoveryStates) {
            if ($state.mode -notin @('api', 'worker') -or [string]$state.nonce -notmatch '^[a-f0-9]{32}$') { continue }
            if ([int]$item.ProcessId -eq [int]$state.pid -and $command -match ('-m\s+app\.dev_runner\s+' + $state.mode + '\b') -and
                $command -match ('--nonce\s+' + [regex]::Escape([string]$state.nonce) + '(?:\s|$)')) {
                $roots += [int]$item.ProcessId
            }
        }
    }
    return @(Select-DevProcessTree -Processes $Processes -RootIds $roots)
}

function Get-DevRecoveryStates {
    param([string]$ProjectRoot)
    foreach ($mode in @('api', 'worker')) {
        $statePath = Join-Path $ProjectRoot ('work\' + $mode + '-process.json')
        if (-not (Test-Path -LiteralPath $statePath)) { continue }
        try {
            $state = Get-Content -LiteralPath $statePath -Raw | ConvertFrom-Json
            [pscustomobject]@{ mode = $mode; pid = $state.pid; nonce = $state.nonce }
        } catch { Write-Verbose "忽略无效启动状态：$statePath" }
    }
}

function ConvertTo-DevProcessRecords {
    param([object[]]$Processes)
    foreach ($item in $Processes) {
        if ($item.Name -eq 'conhost.exe') { continue }
        $actual = Get-Process -Id $item.ProcessId -ErrorAction SilentlyContinue
        if ($null -eq $actual) { continue }
        # CIM timestamps have microsecond precision; store Get-Process's full
        # precision for a second, exact identity check immediately before stop.
        if ($actual.Path -ne $item.ExecutablePath -or
            [math]::Abs(($actual.StartTime.ToUniversalTime() - ([datetime]$item.CreationDate).ToUniversalTime()).TotalMilliseconds) -gt 1) { continue }
        [pscustomobject]@{ id = $actual.Id; startTime = $actual.StartTime.ToUniversalTime().ToString('o'); path = $actual.Path }
    }
}

function ConvertTo-DevStartTime {
    param($Value)
    if ($null -eq $Value) { return $null }
    try {
        if ($Value -is [datetimeoffset]) { return $Value.UtcDateTime }
        return ([datetime]$Value).ToUniversalTime()
    } catch { return $null }
}

function Test-DevProcessIdentity {
    param($Process, $Record)
    $recordedTime = ConvertTo-DevStartTime $Record.startTime
    return $null -ne $Process -and $Process.Id -eq $Record.id -and $Process.Path -eq $Record.path -and
        $null -ne $recordedTime -and $Process.StartTime.ToUniversalTime().Ticks -eq $recordedTime.Ticks
}

function Stop-DevProcessRecords {
    param([object[]]$Records)
    # Children normally start later. Stop them first, then their launchers.
    $seen = @{}
    foreach ($record in @($Records | Sort-Object { ConvertTo-DevStartTime $_.startTime } -Descending)) {
        if ($seen.ContainsKey([int]$record.id)) { continue }
        $actual = Get-Process -Id $record.id -ErrorAction SilentlyContinue
        if (Test-DevProcessIdentity -Process $actual -Record $record) {
            $seen[[int]$record.id] = $true
            Stop-Process -InputObject $actual -ErrorAction Stop
            Wait-Process -InputObject $actual -Timeout 10 -ErrorAction Stop
        }
    }
}
