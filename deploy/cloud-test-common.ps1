# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

function Invoke-CheckedCommand {
    param([string]$Executable, [string[]]$Arguments, [string]$Step = '')
    & $Executable @Arguments
    if ($LASTEXITCODE -ne 0) {
        if ($Step) { throw "Step '$Step' failed: $Executable exited with code $LASTEXITCODE. Review the command output above." }
        throw "$Executable failed (exit $LASTEXITCODE)."
    }
}

function New-CloudTestWorkspace {
    param([string]$RepositoryRoot)
    # Never reuse pytest-of-USER: earlier runs under another Windows security
    # context can leave that directory inaccessible. A unique base also avoids
    # pytest removing another run's temporary files when --basetemp is supplied.
    $path = Join-Path $RepositoryRoot ('work\cloud-test\checks-' + [Guid]::NewGuid().ToString('N'))
    New-Item -ItemType Directory -Path $path -ErrorAction Stop | Out-Null
    return [pscustomobject]@{
        Root = $path
        TemporaryRoot = Join-Path $path 'tmp'
        CacheRoot = Join-Path $path 'cache'
    }
}

function Protect-CloudBackupDirectory {
    param([string]$Path)
    $acl = New-Object Security.AccessControl.DirectorySecurity
    $owner = [Security.Principal.WindowsIdentity]::GetCurrent().User
    $acl.SetOwner($owner)
    $acl.SetAccessRuleProtection($true, $false)
    foreach ($sid in @($owner.Value, 'S-1-5-32-544', 'S-1-5-18') | Select-Object -Unique) {
        $principal = New-Object Security.Principal.SecurityIdentifier($sid)
        $acl.AddAccessRule((New-Object Security.AccessControl.FileSystemAccessRule($principal, 'FullControl', 'ContainerInherit,ObjectInherit', 'None', 'Allow')))
    }
    Set-Acl -LiteralPath $Path -AclObject $acl
}

function Get-CloudChildPath {
    param([string]$Root, [string]$Relative)
    $base = [IO.Path]::GetFullPath($Root).TrimEnd('\', '/')
    if ([IO.Path]::IsPathRooted($Relative)) { throw "Expected a relative path: $Relative" }
    $target = [IO.Path]::GetFullPath((Join-Path $base $Relative))
    if (-not $target.StartsWith($base + [IO.Path]::DirectorySeparatorChar, [StringComparison]::OrdinalIgnoreCase)) {
        throw "Path outside deployment root: $Relative"
    }
    return $target
}

function ConvertTo-CloudPowerShellLiteral {
    param([string]$Value)
    return "'" + $Value.Replace("'", "''") + "'"
}

function ConvertTo-CloudEncodedCommand {
    param([string]$Command)
    return [Convert]::ToBase64String([Text.Encoding]::Unicode.GetBytes($Command))
}

function Get-CloudSshArguments {
    param($Config, [string]$RepositoryRoot)
    if ($Config.Host -notmatch '^[A-Za-z0-9.-]+$' -or $Config.User -notmatch '^[A-Za-z0-9._-]+$') {
        throw 'Invalid SSH host or user.'
    }
    if ([int]$Config.Port -lt 1 -or [int]$Config.Port -gt 65535) { throw 'Invalid SSH port.' }
    $result = @('-F', 'none', '-p', [string]$Config.Port, '-o', 'BatchMode=yes',
        '-o', 'ConnectTimeout=10', '-o', 'StrictHostKeyChecking=yes',
        '-o', 'ClearAllForwardings=yes', '-o', 'ServerAliveInterval=15', '-o', 'ServerAliveCountMax=4')
    if ($Config.IdentityFile) {
        $identity = [string]$Config.IdentityFile
        if (-not [IO.Path]::IsPathRooted($identity)) { $identity = Join-Path $RepositoryRoot $identity }
        if (-not (Test-Path -LiteralPath $identity -PathType Leaf)) {
            throw 'SSH key not found. Run scripts/setup-cloud-test-ssh.ps1 first, or set IdentityFile to an existing key.'
        }
        $result += @('-i', $identity, '-o', 'IdentitiesOnly=yes')
    }
    return $result
}
