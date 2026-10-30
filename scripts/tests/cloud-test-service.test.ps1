# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only
# Validate real generated WinSW configuration without registering any local services.
$ErrorActionPreference='Stop'
$repositoryRoot=[IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..\..'))
$fixture=Join-Path $repositoryRoot ('work\cloud-test-service-tests\'+[Guid]::NewGuid().ToString('N'))
$services=Join-Path $fixture 'services'
$backups=Join-Path $fixture 'backups'
$incoming=Join-Path $fixture 'incoming'
$logs=Join-Path $fixture 'logs'
$release=Join-Path $fixture 'release'
foreach($directory in @($services,$backups,$incoming,$logs,$release)) { New-Item -ItemType Directory -Path $directory -Force | Out-Null }
Set-Content -LiteralPath (Join-Path $incoming 'WinSW-x64.exe') -Value 'fixture-only'
$config=[pscustomobject]@{ServicePrefix='FixtureCloud';NginxRoot=(Join-Path $fixture 'nginx')}
$tokens=$null;$errors=$null
$ast=[Management.Automation.Language.Parser]::ParseFile((Join-Path $repositoryRoot 'deploy/update-cloud-test-native.ps1'),[ref]$tokens,[ref]$errors)
if($errors) { throw 'Native deployment syntax failed.' }
$definition=$ast.Find({param($node) $node -is [Management.Automation.Language.FunctionDefinitionAst] -and $node.Name -eq 'New-CloudService'},$true)
Invoke-Expression $definition.Extent.Text
$commands=New-Object 'System.Collections.Generic.List[object]'
function Get-CimInstance { param($ClassName,$Filter) return $null }
function Invoke-CheckedCommand { param($Executable,$Arguments) $commands.Add([pscustomobject]@{Executable=$Executable;Arguments=$Arguments}) }
foreach($role in @('Api','Worker','Rag','Web')) {
    New-CloudService $role 'C:\fixture\python.exe' '-m fixture' 'C:\fixture\working directory'
    [xml]$xml=Get-Content -LiteralPath (Join-Path $services ($role.ToLowerInvariant()+'.xml')) -Raw -Encoding UTF8
    foreach($required in @('id','name','description','executable','arguments','workingdirectory')) {
        if([string]::IsNullOrWhiteSpace([string]$xml.service.$required)) { throw "WinSW required field missing: $required" }
    }
    if($xml.service.id -ne ('FixtureCloud'+$role)) { throw 'Incorrect service identity.' }
    if($xml.service.serviceaccount.user -ne 'LocalService') { throw 'Expected LocalService account.' }
    if($xml.service.onfailure.action -ne 'restart') { throw 'Expected service restart policy.' }
}
if(@($commands | Where-Object {$_.Arguments[0] -eq 'install'}).Count -ne 4) { throw 'Expected four service registrations.' }
if(@($commands | Where-Object {$_.Arguments[0] -eq 'failure'}).Count -ne 4) { throw 'Expected SCM failure policies for all services.' }
Write-Output 'Passed: all four WinSW roles include required descriptions, service identities, LocalService and SCM restart configuration.'
