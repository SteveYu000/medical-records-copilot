# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot '..\..\deploy\cloud-test-common.ps1')
$fixtureRoot = Join-Path ([IO.Path]::GetTempPath()) 'cloud-test-fixture'
$child = Get-CloudChildPath $fixtureRoot 'releases\version\backend'
if (-not $child.StartsWith($fixtureRoot + '\')) { throw 'Expected a child path.' }
foreach ($relative in @('..\outside', '..\cloud-test-fixture-other', 'C:\outside')) {
    $refused = $false
    try { Get-CloudChildPath $fixtureRoot $relative | Out-Null } catch { $refused = $true }
    if (-not $refused) { throw "Path escape accepted: $relative" }
}
$value = "C:\apps\O'Brien\`$literal`npath"
$literal = ConvertTo-CloudPowerShellLiteral $value
$decoded = [Text.Encoding]::Unicode.GetString([Convert]::FromBase64String((ConvertTo-CloudEncodedCommand $literal)))
if ((& ([scriptblock]::Create($decoded))) -cne $value) { throw 'Remote literal did not round trip.' }
$config = [pscustomobject]@{ Host='example.test'; Port=22; User='Administrator'; IdentityFile='' }
$arguments = @(Get-CloudSshArguments $config $fixtureRoot)
if ($arguments -notcontains 'BatchMode=yes' -or $arguments -notcontains 'StrictHostKeyChecking=yes') { throw 'Expected secure noninteractive SSH arguments.' }
foreach ($field in @('Host', 'User')) {
    $modified = $config | ConvertTo-Json | ConvertFrom-Json
    $modified.$field = 'bad; command'
    $refused = $false
    try { Get-CloudSshArguments $modified $fixtureRoot | Out-Null } catch { $refused = $true }
    if (-not $refused) { throw 'Invalid SSH destination accepted.' }
}
Write-Output 'Passed: deployment path boundaries, remote quoting, UTF-16 commands and SSH authentication options.'
$fixtureDependencies='[{"name":"fastapi","version":"0.142.2"},{"name":"kuzu","version":"0.11.3"}]'
$fixtureConstraints=@(foreach($package in ($fixtureDependencies | ConvertFrom-Json)) { $package.name+'=='+$package.version })
if(($fixtureConstraints -join ',') -ne 'fastapi==0.142.2,kuzu==0.11.3') { throw 'Dependency JSON arrays must produce one constraint per package on PowerShell 5.1.' }
Write-Output 'Passed: PowerShell 5.1 dependency array conversion.'
