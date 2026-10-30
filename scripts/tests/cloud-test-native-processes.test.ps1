# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only
$ErrorActionPreference='Stop'
Set-StrictMode -Version Latest
$repositoryRoot=[IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..\..'))
. ([scriptblock]::Create([IO.File]::ReadAllText((Join-Path $repositoryRoot 'scripts/dev-processes.ps1'))))
$tokens=$null;$errors=$null
$ast=[Management.Automation.Language.Parser]::ParseFile((Join-Path $repositoryRoot 'deploy/update-cloud-test-native.ps1'),[ref]$tokens,[ref]$errors)
if($errors){throw 'Native deployment syntax failed.'}
$definition=$ast.Find({param($node) $node -is [Management.Automation.Language.FunctionDefinitionAst] -and $node.Name -eq 'Get-NativeLegacyProcesses'},$true)
Invoke-Expression $definition.Extent.Text
$source='C:\fixture'
$nginx='C:\fixture\tools\nginx\nginx.exe'
if(@(Get-NativeLegacyProcesses $source $nginx @()).Count -ne 0){throw 'An empty process list must be accepted.'}
$date=[datetime]'2026-10-30T00:00:00Z'
function New-ProcessFixture($Id,$Parent,$Executable,$Command,$Offset) {
    [pscustomobject]@{ProcessId=$Id;ParentProcessId=$Parent;ExecutablePath=$Executable;CommandLine=$Command;Name=[IO.Path]::GetFileName($Executable);CreationDate=$date.AddSeconds($Offset)}
}
$processes=@(
 (New-ProcessFixture 10 1 'C:\fixture\.venv\Scripts\python.exe' 'python -m uvicorn app.main:app' 1),
 (New-ProcessFixture 11 10 'C:\Python312\python.exe' 'python -m uvicorn app.main:app' 2),
 (New-ProcessFixture 20 1 $nginx 'nginx' 3),
 (New-ProcessFixture 21 20 $nginx 'nginx' 4),
 (New-ProcessFixture 30 1 'C:\other\nginx.exe' 'nginx' 5)
)
$ids=@(Get-NativeLegacyProcesses $source $nginx $processes | ForEach-Object {$_.ProcessId} | Sort-Object -Unique)
if(($ids -join ',') -ne '10,11,20,21'){throw 'Project process selection included unrelated processes or lost children.'}
$unrelated=@($processes | Where-Object {$_.ProcessId -eq 30})
if(@(Get-NativeLegacyProcesses $source $nginx $unrelated).Count -ne 0){throw 'Unrelated Nginx must remain untouched.'}
Write-Output 'Passed: empty legacy process lists, project Python/Nginx child trees and unrelated process exclusion.'
