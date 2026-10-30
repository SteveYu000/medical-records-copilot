# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only
# Invoked over SSH by scripts/publish-test.ps1. Requires the existing IIS/WinSW deployment.
# Compatible with Windows PowerShell 5.1 on Server 2022.
[CmdletBinding()]
param(
    [Parameter(Mandatory=$true)][string]$ProjectRoot,
    [Parameter(Mandatory=$true)][ValidatePattern('^[0-9a-f]{40,64}-[0-9a-f]{8}$')][string]$ReleaseId,
    [Parameter(Mandatory=$true)][ValidatePattern('^[0-9a-f]{64}$')][string]$ArchiveHash
)
$ErrorActionPreference = 'Stop'
$env:PYTHONUTF8 = '1'
$env:PYTHONUNBUFFERED = '1'
Set-StrictMode -Version Latest
. (Join-Path $PSScriptRoot 'cloud-test-common.ps1')
$ProjectRoot = [IO.Path]::GetFullPath($ProjectRoot).TrimEnd('\')
$controlRoot = Get-CloudChildPath $ProjectRoot '.deploy'
$incoming = Get-CloudChildPath $controlRoot "incoming/$ReleaseId"
$release = Get-CloudChildPath $controlRoot "releases/$ReleaseId"
$backupRoot = Get-CloudChildPath $controlRoot "backups/$ReleaseId"
$archive = Get-CloudChildPath $incoming 'source.zip'
$helper = Join-Path $PSScriptRoot 'cloud_test_release.py'
$configFile = Get-CloudChildPath $controlRoot 'config.json'
if (-not (Test-Path -LiteralPath $configFile)) {
    throw "Server configuration missing: $configFile. Follow docs/windows-server-2022.md first."
}
$config = Get-Content -LiteralPath $configFile -Raw -Encoding UTF8 | ConvertFrom-Json
if ($config.Environment -ne 'cloud-test' -or [IO.Path]::GetFullPath($config.ProjectRoot).TrimEnd('\') -ine $ProjectRoot) {
    throw 'This server configuration does not identify the requested cloud test project.'
}
if ($config.IisSite -notmatch '^[A-Za-z0-9 _.-]+$' -or $config.IisSite -like '*REPLACE*' -or
    $config.TestUrl -notmatch '^https://[^/\s]+/?$' -or $config.TestUrl -like '*REPLACE*') {
    throw 'Configure the actual test IIS site and trusted HTTPS TestUrl in .deploy/config.json.'
}
if ([int]$config.ApiPort -lt 1 -or [int]$config.ApiPort -gt 65535 -or
    [int]$config.RagPort -lt 1 -or [int]$config.RagPort -gt 65535 -or $config.ApiPort -eq $config.RagPort) {
    throw 'Invalid API or RAG port.'
}
if ($config.RagRequirements -notin @('requirements.txt', 'requirements-local.txt')) { throw 'Invalid RagRequirements.' }
if ((Get-FileHash -LiteralPath $archive -Algorithm SHA256).Hash.ToLowerInvariant() -ne $ArchiveHash) { throw 'Archive SHA-256 mismatch.' }
if (-not (Test-Path -LiteralPath (Join-Path $ProjectRoot 'backend/.env'))) { throw 'Existing backend/.env is required.' }
Import-Module WebAdministration -ErrorAction Stop
$sitePath = 'IIS:\Sites\' + $config.IisSite
$site = Get-Item -LiteralPath $sitePath
$oldPhysicalPath = [Environment]::ExpandEnvironmentVariables([string]$site.physicalPath)
$oldPhysicalPath = [IO.Path]::GetFullPath($oldPhysicalPath).TrimEnd('\')
$originalDist = Join-Path $ProjectRoot 'frontend\dist'
$releasePrefix = (Join-Path $controlRoot 'releases') + '\'
if ($oldPhysicalPath -ine $originalDist -and -not $oldPhysicalPath.StartsWith($releasePrefix, [StringComparison]::OrdinalIgnoreCase)) {
    throw 'The IIS site is not serving this project. Check IisSite before publication.'
}
$webConfig = Join-Path $oldPhysicalPath 'web.config'
if (-not (Test-Path -LiteralPath $webConfig)) { throw 'The existing IIS web.config is required.' }
$serviceSpecs = @(
    @{ Role='Api'; Name=$config.ApiService; Xml=$config.ApiXml; Environment='.venv'; Directory='backend' },
    @{ Role='Worker'; Name=$config.WorkerService; Xml=$config.WorkerXml; Environment='.venv'; Directory='backend' },
    @{ Role='Rag'; Name=$config.RagService; Xml=$config.RagXml; Environment='.rag-venv'; Directory='backend/app/modules/pdf检索' }
)
if (@($serviceSpecs.Name | Select-Object -Unique).Count -ne 3) { throw 'Three distinct service names are required.' }
foreach ($spec in $serviceSpecs) {
    if ($spec.Name -notmatch '^[A-Za-z0-9_.-]+$') { throw 'Invalid service name.' }
    $spec.XmlPath = Get-CloudChildPath $ProjectRoot $spec.Xml
    [xml]$xml = Get-Content -LiteralPath $spec.XmlPath -Raw -Encoding UTF8
    if ($xml.service.id -ne $spec.Name -or -not $xml.service.executable -or -not $xml.service.workingdirectory) {
        throw "WinSW configuration mismatch for $($spec.Name)."
    }
    $wrapper = [IO.Path]::ChangeExtension($spec.XmlPath, '.exe')
    $service = Get-CimInstance Win32_Service -Filter "Name='$($spec.Name)'"
    if (-not $service -or $service.PathName.Trim('"') -ine $wrapper) {
        throw "Service $($spec.Name) is not registered with the configured WinSW wrapper."
    }
    $spec.OriginalStatus = [string](Get-Service -Name $spec.Name).Status
}
Get-Command $config.PythonLauncher, npm.cmd -ErrorAction Stop | Out-Null
New-Item -ItemType Directory -Path (Join-Path $controlRoot 'logs') -Force | Out-Null
$lock = $null
$transcript = $false
$stoppedServices = @()
$maintenanceStarted = $false
$migrationStarted = $false
$siteWasStarted = ($site.state -eq 'Started')

function Wait-CloudProbe {
    param([string]$Name, [scriptblock]$Probe, [int]$Seconds = 120)
    $timer = [Diagnostics.Stopwatch]::StartNew()
    do {
        try { if (& $Probe) { Write-Output "$Name ready."; return } } catch { }
        foreach ($spec in $serviceSpecs) {
            if ((Get-Service -Name $spec.Name).Status -ne 'Running') { throw "$($spec.Name) stopped; inspect its WinSW log." }
        }
        Start-Sleep -Milliseconds 1000
    } while ($timer.Elapsed.TotalSeconds -lt $Seconds)
    throw "$Name did not become ready within $Seconds seconds."
}

try {
    $lock = [IO.File]::Open((Join-Path $controlRoot 'deploy.lock'), 'OpenOrCreate', 'ReadWrite', 'None')
    Start-Transcript -Path (Join-Path $controlRoot "logs/$ReleaseId.log") | Out-Null
    $transcript = $true
    Write-Output "Preparing release $ReleaseId; running services remain active during the build."
    # Extract with the existing interpreter, before trusting or importing candidate application code.
    $existingPython = Join-Path $ProjectRoot '.venv\Scripts\python.exe'
    if (-not (Test-Path -LiteralPath $existingPython)) { throw 'Existing project .venv is required; initialize the server first.' }
    Invoke-CheckedCommand $existingPython @('-X', 'utf8', $helper, 'extract', $archive, $release)
    $manifest = Get-Content -LiteralPath (Join-Path $release 'release-manifest.json') -Raw -Encoding UTF8 | ConvertFrom-Json
    if ($ReleaseId.Split('-')[0] -ne $manifest.commit) { throw 'Release ID does not match the archived commit.' }
    $python = Join-Path $release '.venv\Scripts\python.exe'
    $ragPython = Join-Path $release '.rag-venv\Scripts\python.exe'
    Invoke-CheckedCommand $config.PythonLauncher @('-3.12', '-m', 'venv', (Join-Path $release '.venv'))
    Invoke-CheckedCommand $config.PythonLauncher @('-3.12', '-m', 'venv', (Join-Path $release '.rag-venv'))
    Push-Location $release
    try {
        Invoke-CheckedCommand $python @('-m', 'pip', 'install', '-r', 'backend/requirements.lock')
        Invoke-CheckedCommand $python @('-m', 'pip', 'install', '-e', './backend', '--no-deps')
        Invoke-CheckedCommand $ragPython @('-m', 'pip', 'install', '-r', "backend/app/modules/pdf检索/$($config.RagRequirements)")
        Invoke-CheckedCommand 'npm.cmd' @('--prefix', 'frontend', 'ci')
        Invoke-CheckedCommand 'npm.cmd' @('--prefix', 'frontend', 'run', 'build')
    } finally { Pop-Location }
    # Build the distributable source before adding server-only .env files or data links.
    # Apply the original restrictive ACL to empty files BEFORE writing server secrets.
    foreach ($relative in @('backend/.env', '.env', 'backend/app/modules/pdf检索/.env')) {
        $original = Join-Path $ProjectRoot $relative
        $candidateEnv = Join-Path $release $relative
        if (Test-Path -LiteralPath $original) {
            [IO.File]::WriteAllBytes($candidateEnv, [byte[]]@())
            Set-Acl -LiteralPath $candidateEnv -AclObject (Get-Acl -LiteralPath $original)
        }
    }
    Invoke-CheckedCommand $python @('-X', 'utf8', $helper, 'prepare', $ProjectRoot, $release, '--rag-port', [string]$config.RagPort)
    # Defaults such as web-description caches also remain in the original backend/data directory.
    $sharedData = Join-Path $ProjectRoot 'backend\data'
    New-Item -ItemType Directory -Path $sharedData -Force | Out-Null
    New-Item -ItemType Junction -Path (Join-Path $release 'backend\data') -Target $sharedData | Out-Null
    Copy-Item -LiteralPath $webConfig -Destination (Join-Path $release 'frontend\dist\web.config')
    Push-Location (Join-Path $release 'backend')
    try { Invoke-CheckedCommand $python @('-X', 'utf8', '-c', 'import app.main; import app.cli; import app.modules.reasonableness.scheduler') }
    finally { Pop-Location }
    Push-Location (Join-Path $release 'backend\app\modules\pdf检索')
    try { Invoke-CheckedCommand $ragPython @('-X', 'utf8', '-c', 'import api') }
    finally { Pop-Location }

    New-Item -ItemType Directory -Path $backupRoot -Force | Out-Null
    Protect-CloudBackupDirectory $backupRoot
    foreach ($spec in $serviceSpecs) { Copy-Item -LiteralPath $spec.XmlPath -Destination (Join-Path $backupRoot ($spec.Role + '.xml')) }
    $previous = @{ PhysicalPath=$oldPhysicalPath; SiteWasStarted=$siteWasStarted; Services=$serviceSpecs }
    $previous | ConvertTo-Json -Depth 6 | Set-Content -LiteralPath (Join-Path $backupRoot 'previous.json') -Encoding UTF8
    if ($siteWasStarted) { Stop-Website -Name $config.IisSite }
    $maintenanceStarted = $true
    foreach ($role in @('Worker', 'Api', 'Rag')) {
        $spec = $serviceSpecs | Where-Object { $_.Role -eq $role }
        $stoppedServices += $spec.Name
        Stop-Service -Name $spec.Name -ErrorAction Stop
        (Get-Service -Name $spec.Name).WaitForStatus('Stopped', [TimeSpan]::FromSeconds(90))
    }
    Invoke-CheckedCommand $python @('-X', 'utf8', $helper, 'backup', (Join-Path $release 'backend'), $backupRoot, '--pg-dump', [string]$config.PgDump)
    $migrationStarted = $true
    Push-Location (Join-Path $release 'backend')
    try { Invoke-CheckedCommand $python @('-m', 'alembic', 'upgrade', 'head') } finally { Pop-Location }
    foreach ($spec in $serviceSpecs) {
        [xml]$xml = Get-Content -LiteralPath $spec.XmlPath -Raw -Encoding UTF8
        $xml.service.executable = [string](Join-Path $release ($spec.Environment + '\Scripts\python.exe'))
        $xml.service.workingdirectory = [string](Join-Path $release $spec.Directory)
        if ($spec.Role -eq 'Api') {
            $xml.service.arguments = "-m uvicorn app.main:app --host 127.0.0.1 --port $($config.ApiPort) --proxy-headers --forwarded-allow-ips=127.0.0.1"
        } elseif ($spec.Role -eq 'Worker') {
            $xml.service.arguments = '-m app.cli worker'
        } else {
            $xml.service.arguments = "-m uvicorn api:app --host 127.0.0.1 --port $($config.RagPort)"
        }
        # Service account, logs, dependencies and failure policy are preserved.
        $xml.Save($spec.XmlPath)
    }
    Set-ItemProperty -LiteralPath $sitePath -Name physicalPath -Value (Join-Path $release 'frontend\dist')
    foreach ($role in @('Rag', 'Api', 'Worker')) {
        $spec = $serviceSpecs | Where-Object { $_.Role -eq $role }
        Start-Service -Name $spec.Name
        (Get-Service -Name $spec.Name).WaitForStatus('Running', [TimeSpan]::FromSeconds(60))
    }
    Wait-CloudProbe 'API' { (Invoke-RestMethod -Uri "http://127.0.0.1:$($config.ApiPort)/api/health/ready" -TimeoutSec 5).ok -eq $true }
    Wait-CloudProbe 'RAG' { (Invoke-RestMethod -Uri "http://127.0.0.1:$($config.RagPort)/health" -TimeoutSec 5).status -eq 'ok' }
    $body = [Text.Encoding]::UTF8.GetBytes('{"query":"病历书写","topk":1}')
    $search = Invoke-RestMethod -Uri "http://127.0.0.1:$($config.RagPort)/search" -Method Post -ContentType 'application/json' -Body $body -TimeoutSec 180
    if ($search.count -lt 1) { throw 'RAG returned no results for the knowledge smoke test.' }
    Start-Website -Name $config.IisSite
    $baseUrl = $config.TestUrl.TrimEnd('/')
    Wait-CloudProbe 'HTTPS API' { (Invoke-RestMethod -Uri "$baseUrl/api/health/ready" -TimeoutSec 10).ok -eq $true } 60
    $page = Invoke-WebRequest -UseBasicParsing -Uri "$baseUrl/" -TimeoutSec 20
    if ($page.StatusCode -ne 200 -or $page.Content -notmatch '<html') { throw 'HTTPS frontend check failed.' }
    foreach ($spec in $serviceSpecs) {
        if ((Get-Service -Name $spec.Name).Status -ne 'Running') { throw "$($spec.Name) stopped during verification; inspect its WinSW log." }
    }
    @{ Commit=$manifest.commit; Release=$release; Backup=$backupRoot; PublishedAt=[DateTime]::UtcNow.ToString('o'); TestUrl=$baseUrl } |
        ConvertTo-Json | Set-Content -LiteralPath (Join-Path $controlRoot 'current.json') -Encoding UTF8
    Write-Output "Published $($manifest.commit) to $baseUrl"
    Write-Output "Database backup and previous service configuration: $backupRoot"
} catch {
    if ($migrationStarted) {
        # A failed/partial migration may also be incompatible with the previous code.
        foreach ($spec in $serviceSpecs) { Stop-Service -Name $spec.Name -ErrorAction SilentlyContinue }
        Stop-Website -Name $config.IisSite -ErrorAction SilentlyContinue
        Write-Warning "Publication stopped after migration began. Site remains stopped. Backup: $backupRoot. Verify schema compatibility before restoring previous.json and service XML; the database has NOT been rolled back."
    } elseif ($maintenanceStarted) {
        foreach ($spec in $serviceSpecs) {
            if ($spec.Name -in $stoppedServices -and $spec.OriginalStatus -eq 'Running') { Start-Service -Name $spec.Name -ErrorAction Continue }
        }
        if ($siteWasStarted) { Start-Website -Name $config.IisSite -ErrorAction Continue }
    }
    throw
} finally {
    if ($transcript) { Stop-Transcript | Out-Null }
    if ($lock) { $lock.Dispose() }
}
