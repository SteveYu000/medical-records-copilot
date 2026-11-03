# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
$repositoryRoot = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..\..'))
. (Join-Path $repositoryRoot 'deploy/cloud-test-common.ps1')
$python = Join-Path $repositoryRoot '.venv/Scripts/python.exe'
$first = New-CloudTestWorkspace -RepositoryRoot $repositoryRoot
$second = New-CloudTestWorkspace -RepositoryRoot $repositoryRoot
if ($first.Root -eq $second.Root) { throw 'Test runs must not share a workspace.' }
foreach ($workspace in @($first, $second)) {
    $expected = Get-CloudChildPath $repositoryRoot ('work/cloud-test/' + [IO.Path]::GetFileName($workspace.Root))
    if ($workspace.Root -ne $expected -or -not (Test-Path -LiteralPath $workspace.Root -PathType Container)) {
        throw 'Expected a newly created workspace inside the repository.'
    }
    if (Test-Path -LiteralPath $workspace.TemporaryRoot) { throw 'Do not reuse an existing pytest base directory.' }
}
$sentinel = Join-Path $first.Root 'retained.txt'
Set-Content -LiteralPath $sentinel -Value 'another test run'
$fixture = Join-Path $second.Root 'test_workspace.py'
$body = @'
import os
from pathlib import Path

def test_explicit_base_bypasses_legacy_system_temp(tmp_path, tmp_path_factory, pytestconfig):
    expected = Path(os.environ['MRC_WORKSPACE_FIXTURE'])
    assert tmp_path.is_relative_to(expected / 'tmp')
    assert tmp_path_factory.getbasetemp() == expected / 'tmp'
    assert pytestconfig.cache._cachedir == expected / 'cache'
    (tmp_path / 'fixture.txt').write_text('writable', encoding='utf-8')
    assert (tmp_path / 'fixture.txt').read_text(encoding='utf-8') == 'writable'
'@
[IO.File]::WriteAllText($fixture, $body, (New-Object Text.UTF8Encoding($false)))
# A regular file cannot be used as a temporary directory. No ACLs or global
# temporary directories are changed to reproduce the invalid legacy root.
$invalidTemp = Join-Path $second.Root 'invalid-system-temp'
Set-Content -LiteralPath $invalidTemp -Value 'not a directory'
$savedEnvironment = @{}
foreach ($name in @('TEMP', 'TMP', 'MRC_WORKSPACE_FIXTURE', 'PYTEST_DISABLE_PLUGIN_AUTOLOAD')) {
    $savedEnvironment[$name] = [Environment]::GetEnvironmentVariable($name, 'Process')
}
try {
    $env:TEMP = $invalidTemp
    $env:TMP = $invalidTemp
    $env:MRC_WORKSPACE_FIXTURE = $second.Root
    $env:PYTEST_DISABLE_PLUGIN_AUTOLOAD = '1'
    Invoke-CheckedCommand $python @('-X', 'utf8', '-m', 'pytest', $fixture, '-q',
        '--basetemp', $second.TemporaryRoot, '-o', ('cache_dir=' + $second.CacheRoot)) -Step 'Workspace regression'
} finally {
    foreach ($name in $savedEnvironment.Keys) {
        [Environment]::SetEnvironmentVariable($name, $savedEnvironment[$name], 'Process')
    }
}
if ((Get-Content -LiteralPath $sentinel -Raw).Trim() -ne 'another test run') { throw 'Another run was modified.' }
$message = ''
try { Invoke-CheckedCommand $python @('-c', 'raise SystemExit(17)') -Step 'Fixture backend tests' }
catch { $message = $_.Exception.Message }
if ($message -notlike '*Fixture backend tests*code 17*') { throw 'Failed command did not identify its stage and exit code.' }
Write-Output 'Passed: isolated pytest temporary files/cache, invalid legacy TEMP bypass, run separation and actionable errors.'
