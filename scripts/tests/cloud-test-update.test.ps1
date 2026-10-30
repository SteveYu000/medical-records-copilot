# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only
# Exercise service-switch failure paths with fake IIS/services/native commands. No network calls.
$ErrorActionPreference = 'Stop'
$repositoryRoot = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..\..'))
$fixtureParent = Join-Path $repositoryRoot ('work\cloud-test-update-tests\' + [Guid]::NewGuid().ToString('N'))

foreach ($scenario in @('build', 'backup', 'migration', 'success')) {
    & {
        param($scenario, $repositoryRoot, $fixtureParent)
        $fixture = Join-Path $fixtureParent $scenario
        $root = Join-Path $fixture 'project'
        $tools = Join-Path $fixture 'tools'
        $releaseId = ('a' * 40) + '-12345678'
        $candidate = Join-Path $root ".deploy\releases\$releaseId"
        foreach ($directory in @('backend', 'frontend/dist', '.venv/Scripts', 'services', ".deploy/incoming/$releaseId")) {
            New-Item -ItemType Directory -Path (Join-Path $root $directory) -Force | Out-Null
        }
        New-Item -ItemType Directory -Path $tools -Force | Out-Null
        Copy-Item -LiteralPath (Join-Path $repositoryRoot 'deploy/update-cloud-test.ps1') -Destination $tools
        Copy-Item -LiteralPath (Join-Path $repositoryRoot 'deploy/cloud_test_release.py') -Destination $tools
        $common = [IO.File]::ReadAllText((Join-Path $repositoryRoot 'deploy/cloud-test-common.ps1'))
        # Replace only the process invoker; all path, script and state handling stays real.
        $common += @'

function Invoke-CheckedCommand {
    param([string]$Executable, [string[]]$Arguments)
    if ($Arguments -contains 'extract') {
        New-Item -ItemType Directory -Path (Join-Path $candidate 'backend/app/modules/pdf检索'), (Join-Path $candidate 'frontend/dist') -Force | Out-Null
        @{ commit=('a' * 40) } | ConvertTo-Json | Set-Content (Join-Path $candidate 'release-manifest.json')
    } elseif ($Arguments -contains 'build' -and $scenario -eq 'build') { throw 'Injected build failure' }
    elseif ($Arguments -contains 'backup') {
        if ($scenario -eq 'backup') { throw 'Injected backup failure' }
        Set-Content -LiteralPath (Join-Path $backupRoot 'database.fixture') -Value 'backup'
    } elseif ($Arguments -contains 'alembic' -and $scenario -eq 'migration') { throw 'Injected migration failure' }
    elseif ($Arguments -contains 'prepare') { Copy-Item (Join-Path $root 'backend/.env') (Join-Path $candidate 'backend/.env') }
    $global:LASTEXITCODE = 0
}
'@
        [IO.File]::WriteAllText((Join-Path $tools 'cloud-test-common.ps1'), $common, (New-Object Text.UTF8Encoding($true)))
        Set-Content -LiteralPath (Join-Path $root 'backend/.env') -Value 'APP_ENV=development'
        Set-Content -LiteralPath (Join-Path $root '.venv/Scripts/python.exe') -Value 'fixture'
        Set-Content -LiteralPath (Join-Path $root 'frontend/dist/web.config') -Value '<configuration />'
        $archive = Join-Path $root ".deploy/incoming/$releaseId/source.zip"
        Set-Content -LiteralPath $archive -Value 'fixture archive'
        $hash = (Get-FileHash -LiteralPath $archive -Algorithm SHA256).Hash.ToLowerInvariant()
        $configuration = Get-Content -LiteralPath (Join-Path $repositoryRoot 'deploy/cloud-test-server.example.json') -Raw | ConvertFrom-Json
        $configuration.ProjectRoot = $root
        $configuration.IisSite = 'FixtureTest'
        $configuration.TestUrl = 'https://fixture.example.test'
        $configuration | ConvertTo-Json | Set-Content (Join-Path $root '.deploy/config.json') -Encoding UTF8
        $serviceStates = @{}
        $registeredWrappers = @{}
        foreach ($role in @('Api', 'Worker', 'Rag')) {
            $name = $configuration.($role + 'Service')
            $xmlPath = Join-Path $root $configuration.($role + 'Xml')
            $content = '<service><id>' + $name + '</id><executable>old-python.exe</executable><arguments>old</arguments><workingdirectory>old-directory</workingdirectory></service>'
            [IO.File]::WriteAllText($xmlPath, $content)
            $registeredWrappers[$name] = [IO.Path]::ChangeExtension($xmlPath, '.exe')
            $serviceStates[$name] = 'Running'
        }
        $siteState = @{ state='Started'; physicalPath=(Join-Path $root 'frontend/dist') }
        $events = New-Object 'System.Collections.Generic.List[string]'
        function Import-Module { param($Name) if ($Name -ne 'WebAdministration') { throw 'Unexpected module' } }
        function Get-Item { param($LiteralPath) if ($LiteralPath -notlike 'IIS:*') { throw 'Unexpected provider read' }; return [pscustomobject]$siteState }
        function Get-CimInstance { param($ClassName, $Filter) return [pscustomobject]@{ PathName=('"' + $registeredWrappers[$Filter.Split("'")[1]] + '"') } }
        function Get-Service {
            param($Name)
            $service = [pscustomobject]@{ Status=$serviceStates[$Name] }
            $service | Add-Member ScriptMethod WaitForStatus { param($status, $timeout) } -PassThru
        }
        function Stop-Service { [CmdletBinding()]param($Name) $serviceStates[$Name]='Stopped'; $events.Add('stop:' + $Name) }
        function Start-Service { [CmdletBinding()]param($Name) $serviceStates[$Name]='Running'; $events.Add('start:' + $Name) }
        function Stop-Website { [CmdletBinding()]param($Name) $siteState.state='Stopped'; $events.Add('site-stop') }
        function Start-Website { [CmdletBinding()]param($Name) $siteState.state='Started'; $events.Add('site-start') }
        function Set-ItemProperty { param($LiteralPath, $Name, $Value) $siteState[$Name]=$Value }
        function Invoke-RestMethod { param($Uri, $TimeoutSec, $Method, $ContentType, $Body) return [pscustomobject]@{ ok=$true; status='ok'; count=1 } }
        function Invoke-WebRequest { param([switch]$UseBasicParsing, $Uri, $TimeoutSec) return [pscustomobject]@{ StatusCode=200; Content='<html>fixture</html>' } }
        $failed = $false
        $failureMessage = ''
        try { & (Join-Path $tools 'update-cloud-test.ps1') -ProjectRoot $root -ReleaseId $releaseId -ArchiveHash $hash }
        catch { $failed = $true; $failureMessage=$_.Exception.Message; Write-Output ("Expected $scenario result: " + $failureMessage) }
        if ($scenario -eq 'success') {
            if ($failed) { throw 'Success path failed.' }
            if ($siteState.physicalPath -ne (Join-Path $candidate 'frontend/dist')) { throw 'IIS did not switch to the new release.' }
            if (-not (Test-Path -LiteralPath (Join-Path $root '.deploy/current.json'))) { throw 'Commit state was not recorded.' }
            foreach ($role in @('Api', 'Worker', 'Rag')) {
                [xml]$xml = Get-Content -LiteralPath (Join-Path $root $configuration.($role + 'Xml')) -Raw -Encoding UTF8
                if (-not $xml.service.executable.StartsWith($candidate)) { throw 'Service executable did not switch.' }
            }
        } else {
            if (-not $failed) { throw "$scenario failure was not propagated." }
            if ($failureMessage -ne "Injected $scenario failure") { throw 'Failure occurred before the intended checkpoint.' }
            if ($scenario -eq 'build' -and $events.Count -gt 0) { throw 'Build failure interrupted the running site.' }
            if ($scenario -eq 'migration') {
                if ($siteState.state -ne 'Stopped' -or @($serviceStates.Values | Where-Object { $_ -ne 'Stopped' }).Count) {
                    throw 'Site/services restarted after a failed migration.'
                }
            }
        }
        if ($scenario -ne 'migration' -and ($siteState.state -ne 'Started' -or @($serviceStates.Values | Where-Object { $_ -ne 'Running' }).Count)) {
            throw 'Original runtime was not preserved or restored.'
        }
        Write-Output "Passed lifecycle scenario: $scenario"
    } $scenario $repositoryRoot $fixtureParent
}
Write-Output 'Passed: failed builds preserve the live site, failed backups restore it, failed migrations stop it, successful publication switches services and IIS.'
