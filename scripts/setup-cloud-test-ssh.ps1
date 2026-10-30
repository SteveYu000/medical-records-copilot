# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only
# Run locally. The generated authorize-key-on-server.ps1 contains ONLY a public key.
[CmdletBinding()]
param([switch]$Unattended)
$ErrorActionPreference = 'Stop'
$repositoryRoot = Split-Path $PSScriptRoot -Parent
$keyDirectory = Join-Path $repositoryRoot 'work\cloud-test-ssh'
$keyFile = Join-Path $keyDirectory 'id_ed25519'
New-Item -ItemType Directory -Path $keyDirectory -Force | Out-Null
$owner = [Security.Principal.WindowsIdentity]::GetCurrent().User
& icacls.exe $keyDirectory /inheritance:r /grant:r ('*' + $owner.Value + ':(OI)(CI)F') | Out-Null
if ($LASTEXITCODE -ne 0) { throw 'Could not protect the key directory.' }
$otherDirectorySids = @((Get-Acl -LiteralPath $keyDirectory).Access | ForEach-Object {
    $sid = $_.IdentityReference.Translate([Security.Principal.SecurityIdentifier]).Value
    if ($sid -ne $owner.Value) { '*' + $sid }
} | Select-Object -Unique)
if ($otherDirectorySids.Count -gt 0) {
    & icacls.exe $keyDirectory /remove @otherDirectorySids | Out-Null
    if ($LASTEXITCODE -ne 0) { throw 'Could not restrict the key directory.' }
}
if (-not (Test-Path -LiteralPath $keyFile)) {
    if ($Unattended) {
        # A dedicated automation key, protected by the owner-only NTFS ACL above.
        # Explicit ProcessStartInfo quoting preserves the empty -N argument on PowerShell 5.1.
        $start = New-Object Diagnostics.ProcessStartInfo
        $start.FileName = (Get-Command ssh-keygen.exe -ErrorAction Stop).Source
        $start.Arguments = '-q -t ed25519 -a 64 -N "" -f "' + $keyFile + '" -C medical-records-cloud-test'
        $start.UseShellExecute = $false
        $start.CreateNoWindow = $true
        $process = [Diagnostics.Process]::Start($start)
        $process.WaitForExit()
        if ($process.ExitCode -ne 0) { throw 'ssh-keygen failed.' }
        $process.Dispose()
    } else {
        # Interactive keys may use a passphrase loaded into ssh-agent before publication.
        & ssh-keygen.exe -t ed25519 -a 64 -f $keyFile -C 'medical-records-cloud-test'
        if ($LASTEXITCODE -ne 0) { throw 'ssh-keygen failed.' }
    }
}
# ssh-keygen sets special file security metadata. icacls changes its DACL without
# Set-Acl trying to write audit metadata that requires SeSecurityPrivilege.
& icacls.exe $keyFile /inheritance:r /grant:r ('*' + $owner.Value + ':F') | Out-Null
if ($LASTEXITCODE -ne 0) { throw 'Could not restrict private key permissions.' }
$otherSids = @((Get-Acl -LiteralPath $keyFile).Access | ForEach-Object {
    $sid = $_.IdentityReference.Translate([Security.Principal.SecurityIdentifier]).Value
    if ($sid -ne $owner.Value) { '*' + $sid }
} | Select-Object -Unique)
if ($otherSids.Count -gt 0) {
    & icacls.exe $keyFile /remove @otherSids | Out-Null
    if ($LASTEXITCODE -ne 0) { throw 'Could not remove additional private key permissions.' }
}
$publicKey = (Get-Content -LiteralPath ($keyFile + '.pub') -Raw).Trim()
if ($publicKey -notmatch '^ssh-ed25519 [A-Za-z0-9+/=]+(?: .*)?$') { throw 'Unexpected public key format.' }
$serverScript = @'
# Run ON THE SERVER in an elevated PowerShell window, once.
# This file contains only a public key. Existing authorized keys are retained.
$ErrorActionPreference = 'Stop'
$publicKey = '__PUBLIC_KEY__'
$keyPath = Join-Path $env:ProgramData 'ssh\administrators_authorized_keys'
New-Item -ItemType Directory -Path (Split-Path $keyPath -Parent) -Force | Out-Null
$existing = @()
if (Test-Path -LiteralPath $keyPath) { $existing = @(Get-Content -LiteralPath $keyPath) }
if ($existing -notcontains $publicKey) {
    [IO.File]::WriteAllLines($keyPath, [string[]]($existing + $publicKey), [Text.Encoding]::ASCII)
}
# Language-independent SIDs: Administrators and SYSTEM only.
icacls.exe $keyPath /inheritance:r /grant:r '*S-1-5-32-544:F' '*S-1-5-18:F' | Out-Null
if ($LASTEXITCODE -ne 0) { throw 'Could not set authorized key permissions.' }
$others = @((Get-Acl -LiteralPath $keyPath).Access | ForEach-Object {
    $sid = $_.IdentityReference.Translate([Security.Principal.SecurityIdentifier]).Value
    if ($sid -notin @('S-1-5-32-544', 'S-1-5-18')) { '*' + $sid }
} | Select-Object -Unique)
if ($others.Count -gt 0) {
    icacls.exe $keyPath /remove @others | Out-Null
    if ($LASTEXITCODE -ne 0) { throw 'Could not restrict authorized key permissions.' }
}
icacls.exe $keyPath /setowner '*S-1-5-32-544' | Out-Null
if ($LASTEXITCODE -ne 0) { throw 'Could not set authorized key owner.' }
Get-Service sshd
# Compare this fingerprint with the first local SSH connection prompt.
ssh-keygen.exe -lf (Join-Path $env:ProgramData 'ssh\ssh_host_ed25519_key.pub')
'@
$serverScript = $serverScript.Replace('__PUBLIC_KEY__', $publicKey.Replace("'", "''"))
$outputFile = Join-Path $keyDirectory 'authorize-key-on-server.ps1'
[IO.File]::WriteAllText($outputFile, $serverScript, (New-Object Text.UTF8Encoding($true)))
Write-Output "Copy ONLY this file through RDP and run it on the server: $outputFile"
Write-Output 'Then connect once interactively to verify the host fingerprint; afterwards run scripts/publish-test.ps1 -Check.'
