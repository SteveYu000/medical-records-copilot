# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only
[CmdletBinding()]
param(
    [string]$ConfigPath = '',
    [switch]$Check,
    [switch]$PackageOnly,
    [switch]$SkipTests
)
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Console]::OutputEncoding = New-Object Text.UTF8Encoding($false)
Set-StrictMode -Version Latest
$repositoryRoot = Split-Path $PSScriptRoot -Parent
. (Join-Path $repositoryRoot 'deploy\cloud-test-common.ps1')
if (-not $ConfigPath) { $ConfigPath = Join-Path $repositoryRoot 'deploy\cloud-test.local.json' }
$config = Get-Content -LiteralPath $ConfigPath -Raw -Encoding UTF8 | ConvertFrom-Json
if ($config.ProjectRoot -notmatch '^[A-Za-z]:\\' -or $config.ProjectRoot -match '[\r\n]') { throw 'Expected an absolute Windows ProjectRoot.' }
$remoteRoot = [string]$config.ProjectRoot
$destination = "$($config.User)@$($config.Host)"
$native = $config.PSObject.Properties.Name -contains 'Runtime' -and $config.Runtime -eq 'native'

function Invoke-RemotePowerShell {
    param([string]$Command)
    $encoded = ConvertTo-CloudEncodedCommand ('$ProgressPreference="SilentlyContinue"; [Console]::OutputEncoding=New-Object Text.UTF8Encoding($false); ' + $Command)
    Invoke-CheckedCommand 'ssh.exe' ($sshArguments + @($destination, "powershell.exe -NoProfile -NonInteractive -ExecutionPolicy Bypass -EncodedCommand $encoded"))
}

if ($Check) {
    $sshArguments = @(Get-CloudSshArguments $config $repositoryRoot)
    $rootLiteral = ConvertTo-CloudPowerShellLiteral $remoteRoot
    $probe = @'
$ErrorActionPreference = 'Stop'
$root = __ROOT__
@{ Computer=$env:COMPUTERNAME; ProjectExists=(Test-Path -LiteralPath $root);
 ConfigExists=(Test-Path -LiteralPath (Join-Path $root '.deploy/config.json'));
 LegacyEnvironmentExists=(Test-Path -LiteralPath (Join-Path $root 'end-api/backend/.env'));
 Services=@(Get-Service -Name '*Medical*','MRCCloud*' -ErrorAction SilentlyContinue | Select-Object Name,@{n='Status';e={[string]$_.Status}});
 Listeners=@(Get-NetTCPConnection -State Listen -ErrorAction SilentlyContinue | Where-Object {$_.LocalPort -in @(80,443,8000,8077)} | Select-Object LocalAddress,LocalPort,OwningProcess)
} | ConvertTo-Json -Depth 4
'@
    Invoke-RemotePowerShell $probe.Replace('__ROOT__', $rootLiteral)
    exit 0
}
$python = Join-Path $repositoryRoot '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $python)) { throw 'Local .venv is required. Initialize local development dependencies first.' }
Push-Location $repositoryRoot
try {
    $commit = (& git rev-parse --verify HEAD).Trim()
    if ($LASTEXITCODE -ne 0) { throw 'Cannot resolve HEAD.' }
    if (-not $PackageOnly) {
        $changes = @(& git status --porcelain --untracked-files=normal)
        if ($LASTEXITCODE -ne 0 -or $changes.Count -gt 0) { throw 'Commit local changes before publishing. PackageOnly exports HEAD and never publishes working files.' }
        $sshArguments = @(Get-CloudSshArguments $config $repositoryRoot)
        Invoke-RemotePowerShell 'Write-Output "SSH authentication succeeded."'
        if (-not $SkipTests) {
            Invoke-CheckedCommand 'npm.cmd' @('--prefix', 'frontend', 'test') -Step 'Frontend tests'
            $testWorkspace = New-CloudTestWorkspace -RepositoryRoot $repositoryRoot
            Write-Host ("Backend test workspace: " + $testWorkspace.Root)
            Invoke-CheckedCommand $python @('-X', 'utf8', '-m', 'pytest', 'backend/tests', '-q',
                '--basetemp', $testWorkspace.TemporaryRoot, '-o', ('cache_dir=' + $testWorkspace.CacheRoot)) -Step 'Backend tests'
        }
    }
    $releaseId = $commit + '-' + [Guid]::NewGuid().ToString('N').Substring(0, 8)
    $localDirectory = Join-Path $repositoryRoot "work\cloud-test\$releaseId"
    New-Item -ItemType Directory -Path $localDirectory -Force | Out-Null
    $archive = Join-Path $localDirectory 'source.zip'
    Invoke-CheckedCommand $python @('-X', 'utf8', 'deploy/cloud_test_release.py', 'pack', $repositoryRoot, $archive) -Step 'Source package'
    $archiveHash = (Get-FileHash -LiteralPath $archive -Algorithm SHA256).Hash.ToLowerInvariant()
    if ($PackageOnly) { Write-Output "Package only: $archive"; exit 0 }
    if ($native) {
        Invoke-CheckedCommand 'npm.cmd' @('--prefix','frontend','run','build') -Step 'Frontend build'
        $frontend = Join-Path $localDirectory 'frontend.zip'
        Invoke-CheckedCommand $python @('-X','utf8','deploy/cloud_test_release.py','frontend-pack',(Join-Path $repositoryRoot 'frontend/dist'),$frontend) -Step 'Frontend package'
        $frontendHash = (Get-FileHash -LiteralPath $frontend -Algorithm SHA256).Hash.ToLowerInvariant()
        $wrapper = Join-Path $repositoryRoot 'work/cloud-test/tools/WinSW-x64.exe'
        if (-not (Test-Path -LiteralPath $wrapper)) {
            New-Item -ItemType Directory -Path (Split-Path $wrapper -Parent) -Force | Out-Null
            Invoke-CheckedCommand 'curl.exe' @('--fail','--location','--silent','--show-error','--output',$wrapper,'https://github.com/winsw/winsw/releases/download/v2.12.0/WinSW-x64.exe')
        }
        if ((Get-FileHash -LiteralPath $wrapper -Algorithm SHA256).Hash.ToLowerInvariant() -ne '05b82d46ad331cc16bdc00de5c6332c1ef818df8ceefcd49c726553209b3a0da') { throw 'WinSW checksum mismatch.' }
    }
    $remoteIncoming = $remoteRoot.TrimEnd('\') + '\.deploy\incoming\' + $releaseId
    $incomingLiteral = ConvertTo-CloudPowerShellLiteral $remoteIncoming
    Invoke-RemotePowerShell ("`$ErrorActionPreference='Stop'; New-Item -ItemType Directory -Path $incomingLiteral -Force | Out-Null")
    # Use SFTP (the default in modern scp), without interpolation in a remote shell.
    $scpArguments = @('-F', 'none', '-P', [string]$config.Port, '-o', 'BatchMode=yes', '-o', 'StrictHostKeyChecking=yes', '-o', 'ConnectTimeout=10')
    if ($config.IdentityFile) {
        $keyPath = [string]$config.IdentityFile
        if (-not [IO.Path]::IsPathRooted($keyPath)) { $keyPath = Join-Path $repositoryRoot $keyPath }
        $scpArguments += @('-i', $keyPath, '-o', 'IdentitiesOnly=yes')
    }
    $files = @($archive, (Join-Path $repositoryRoot 'deploy\update-cloud-test.ps1'),
        (Join-Path $repositoryRoot 'deploy\cloud-test-common.ps1'), (Join-Path $repositoryRoot 'deploy\cloud_test_release.py'))
    if ($native) { $files += @($frontend,$wrapper,(Join-Path $repositoryRoot 'deploy/update-cloud-test-native.ps1'),(Join-Path $repositoryRoot 'deploy/cloud-test-nginx.ps1'),(Join-Path $repositoryRoot 'deploy/renew-cloud-test-cert.ps1'),(Join-Path $repositoryRoot 'scripts/dev-processes.ps1')) }
    # Windows PowerShell 5.1 treats UTF-8 without a BOM as the server ANSI code page.
    $files = @($files | ForEach-Object {
        if ([IO.Path]::GetExtension($_) -ieq '.ps1') {
            $uploadScript = Join-Path $localDirectory ([IO.Path]::GetFileName($_))
            [IO.File]::WriteAllText($uploadScript, [IO.File]::ReadAllText($_), (New-Object Text.UTF8Encoding($true)))
            $uploadScript
        } else { $_ }
    })
    $remoteSftpDirectory = $remoteIncoming.Replace('\', '/') + '/'
    Invoke-CheckedCommand 'scp.exe' ($scpArguments + $files + @("${destination}:$remoteSftpDirectory"))
    $updateName = 'update-cloud-test.ps1'
    if ($native) { $updateName = 'update-cloud-test-native.ps1' }
    $update = ConvertTo-CloudPowerShellLiteral ($remoteIncoming + '\' + $updateName)
    $rootLiteral = ConvertTo-CloudPowerShellLiteral $remoteRoot
    $extra = ''
    if ($native) { $extra = " -FrontendHash '$frontendHash'" }
    Invoke-RemotePowerShell ("`$ErrorActionPreference='Stop'; & $update -ProjectRoot $rootLiteral -ReleaseId '$releaseId' -ArchiveHash '$archiveHash'$extra; if (`$LASTEXITCODE) { exit `$LASTEXITCODE }")
    Write-Output "Published commit $commit. Use scripts/publish-test.ps1 -Check to inspect running services."
} finally { Pop-Location }
