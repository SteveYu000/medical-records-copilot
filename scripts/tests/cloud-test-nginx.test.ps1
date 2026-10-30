# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only
$ErrorActionPreference='Stop'
Set-StrictMode -Version Latest
$repositoryRoot=[IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..\..'))
. ([scriptblock]::Create([IO.File]::ReadAllText((Join-Path $repositoryRoot 'deploy/cloud-test-nginx.ps1'))))
$config=[pscustomobject]@{ProjectRoot='C:\apps\fixture';NginxRoot='C:\nginx';ApiPort=8000;PublicPort=80}
$http=Get-CloudNginxConfiguration $config 'C:\releases\one' 'C:\run' 'C:\logs'
if($http -notmatch 'listen 80;' -or $http -notmatch 'location \^~ /\.well-known/acme-challenge/' -or $http -match 'ssl_certificate') {throw 'HTTP challenge configuration failed.'}
$config|Add-Member -NotePropertyName Tls -NotePropertyValue ([pscustomobject]@{Enabled=$true;RedirectHttp=$true;ServerName='203.0.113.10';Port=443;Certificate='C:\apps\fixture\.deploy\tls\production\certificates\203.0.113.10.crt';Key='C:\apps\fixture\.deploy\tls\production\certificates\203.0.113.10.key'})
$https=Get-CloudNginxConfiguration $config 'C:\releases\two' 'C:\run' 'C:\logs'
foreach($required in @('listen 443 ssl default_server;','return 308 https://203.0.113.10$request_uri;','root "C:/releases/two/frontend/dist";','proxy_buffering off;','ssl_protocols TLSv1.2 TLSv1.3;','try_files $uri =404;')) {
 if(-not $https.Contains($required)){throw ('TLS configuration missing: '+$required)}
}
if($https -notmatch 'ssl_certificate "C:/apps/fixture/\.deploy/tls/production/certificates/203\.0\.113\.10\.crt";'){throw 'Certificate must remain in stable storage across releases.'}
$config.Tls.RedirectHttp=$false
$parallel=Get-CloudNginxConfiguration $config 'C:\releases\two' 'C:\run' 'C:\logs'
if($parallel -match 'return 308' -or $parallel -notmatch 'listen 443 ssl'){throw 'Safe parallel HTTP/HTTPS setup failed.'}
$config.Tls.ServerName='bad; inject'
$refused=$false
try {Get-CloudNginxConfiguration $config 'C:\release' 'C:\run' 'C:\logs'|Out-Null}catch{$refused=$true}
if(-not $refused){throw 'Invalid server name was accepted.'}
Write-Output 'Passed: HTTP-01 challenge exception, TLS listener, fixed HTTPS redirect, stable certificate paths, streaming proxy and safe setup mode.'
