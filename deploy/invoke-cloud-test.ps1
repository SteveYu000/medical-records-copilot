# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only
[CmdletBinding()]
param([Parameter(Mandatory=$true)][string]$CommandFile)
$ErrorActionPreference = 'Stop'
$repositoryRoot = Split-Path $PSScriptRoot -Parent
. (Join-Path $PSScriptRoot 'cloud-test-common.ps1')
[Console]::OutputEncoding = New-Object Text.UTF8Encoding($false)
$OutputEncoding = [Console]::OutputEncoding
$config = Get-Content -LiteralPath (Join-Path $PSScriptRoot 'cloud-test.local.json') -Raw -Encoding UTF8 | ConvertFrom-Json
$sshArguments = @(Get-CloudSshArguments $config $repositoryRoot)
$destination = "$($config.User)@$($config.Host)"
$prefix = '$ErrorActionPreference="Stop"; $ProgressPreference="SilentlyContinue"; $env:PYTHONUTF8="1"; [Console]::OutputEncoding=New-Object Text.UTF8Encoding($false); '
function Invoke-RemoteCommand([string]$Command) {
    $encoded = ConvertTo-CloudEncodedCommand ($prefix + $Command)
    Invoke-CheckedCommand 'ssh.exe' ($sshArguments + @($destination, "powershell.exe -NoProfile -NonInteractive -ExecutionPolicy Bypass -EncodedCommand $encoded"))
}
$identifier = [Guid]::NewGuid().ToString('N')
$localDirectory = Join-Path $repositoryRoot 'work\cloud-test\operations'
New-Item -ItemType Directory -Path $localDirectory -Force | Out-Null
$localScript = Join-Path $localDirectory ($identifier + '.ps1')
[IO.File]::WriteAllText($localScript, [IO.File]::ReadAllText((Resolve-Path -LiteralPath $CommandFile)), (New-Object Text.UTF8Encoding($true)))
$remoteDirectory = $config.ProjectRoot.TrimEnd('\') + '\.deploy\operations'
Invoke-RemoteCommand ('New-Item -ItemType Directory -Path ' + (ConvertTo-CloudPowerShellLiteral $remoteDirectory) + ' -Force | Out-Null')
$scpArguments = @('-F','none','-P',[string]$config.Port,'-o','BatchMode=yes','-o','StrictHostKeyChecking=yes','-o','ConnectTimeout=10')
if ($config.IdentityFile) {
    $identity = [string]$config.IdentityFile
    if (-not [IO.Path]::IsPathRooted($identity)) { $identity = Join-Path $repositoryRoot $identity }
    $scpArguments += @('-i',$identity,'-o','IdentitiesOnly=yes')
}
Invoke-CheckedCommand 'scp.exe' ($scpArguments + @($localScript, "${destination}:$($remoteDirectory.Replace('\','/'))/"))
Invoke-RemoteCommand ('& ' + (ConvertTo-CloudPowerShellLiteral ($remoteDirectory + '\' + $identifier + '.ps1')))
