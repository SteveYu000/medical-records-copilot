# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only
[CmdletBinding()]
param(
    [Parameter(Mandatory=$true)][string]$ProjectRoot,
    [switch]$Staging,
    [switch]$Force
)
$ErrorActionPreference='Stop'
$ProgressPreference='SilentlyContinue'
$env:PYTHONUTF8='1'
[Console]::OutputEncoding=New-Object Text.UTF8Encoding($false)
$control=Join-Path $ProjectRoot '.deploy'
$config=Get-Content -LiteralPath (Join-Path $control 'config.json') -Raw -Encoding UTF8|ConvertFrom-Json
if($config.Environment -ne 'cloud-test' -or -not $config.Tls.Enabled){throw 'TLS is not configured for this cloud test project.'}
$tls=Join-Path $control 'tls'
$mode='production'
$server='https://acme-v02.api.letsencrypt.org/directory'
if($Staging){$mode='staging';$server='https://acme-staging-v02.api.letsencrypt.org/directory'}
$store=Join-Path $tls $mode
$certificate=Join-Path $store ('certificates/'+$config.Tls.ServerName+'.crt')
$stateFile=Join-Path $tls ('renew-'+$mode+'-status.json')
$lock=$null
$transcript=$false
$attempt=[DateTime]::UtcNow.ToString('o')
try {
    # The publishing command uses this same lock, so a reload cannot race a version switch.
    $lock=[IO.File]::Open((Join-Path $control 'deploy.lock'),'OpenOrCreate','ReadWrite','None')
    Start-Transcript -Path (Join-Path $tls ('logs/renew-'+$mode+'-'+[DateTime]::UtcNow.ToString('yyyyMMddTHHmmssZ')+'.log'))|Out-Null
    $transcript=$true
    $before=(Get-FileHash -LiteralPath $certificate -Algorithm SHA256).Hash
    $options=@('--accept-tos','--disable-cn','--domains',[string]$config.Tls.ServerName,'--http','--http.webroot',(Join-Path $control 'acme-webroot'),'--key-type','ec256','--http-timeout','30','--cert.timeout','120','--server',$server,'--path',$store,'renew','--profile','shortlived','--no-random-sleep')
    if($Force){$options+=@('--days','365')}else{$options+='--dynamic'}
    # Task Scheduler supplies independent randomized start delays.
    & (Join-Path $tls 'tools/lego.exe') @options
    if($LASTEXITCODE -ne 0){throw 'Let us Encrypt renewal failed.'}
    $changed=$before -ne (Get-FileHash -LiteralPath $certificate -Algorithm SHA256).Hash
    if($changed -and -not $Staging){
        $current=Get-Content -LiteralPath (Join-Path $control 'current.json') -Raw -Encoding UTF8|ConvertFrom-Json
        $nginx=Join-Path $config.NginxRoot 'nginx.exe'
        $nginxConfig=Join-Path $current.Release 'nginx-cloud-test.conf'
        & $nginx -p ($config.NginxRoot.Replace('\','/')+'/') -c $nginxConfig -t
        if($LASTEXITCODE -ne 0){throw 'Nginx rejected the renewed certificate.'}
        & $nginx -p ($config.NginxRoot.Replace('\','/')+'/') -c $nginxConfig -s reload
        if($LASTEXITCODE -ne 0){Restart-Service -Name ($config.ServicePrefix+'Web')}
    }
    $pem=[IO.File]::ReadAllText($certificate)
    $match=[regex]::Match($pem,'(?s)-----BEGIN CERTIFICATE-----(.*?)-----END CERTIFICATE-----')
    $der=[Convert]::FromBase64String(($match.Groups[1].Value -replace '\s',''))
    $publicCertificate=New-Object Security.Cryptography.X509Certificates.X509Certificate2 -ArgumentList (,$der)
    @{Success=$true;AttemptedAt=$attempt;CompletedAt=[DateTime]::UtcNow.ToString('o');Renewed=$changed;Issuer=$publicCertificate.Issuer;ExpiresAt=$publicCertificate.NotAfter.ToUniversalTime().ToString('o')}|
        ConvertTo-Json|Set-Content -LiteralPath $stateFile -Encoding UTF8
    Write-Output ('Certificate renewal check succeeded; renewed='+$changed+'; expires='+$publicCertificate.NotAfter.ToUniversalTime().ToString('o'))
}catch{
    @{Success=$false;AttemptedAt=$attempt;FailedAt=[DateTime]::UtcNow.ToString('o');Error=$_.Exception.Message}|
        ConvertTo-Json|Set-Content -LiteralPath $stateFile -Encoding UTF8
    throw
}finally{
    if($transcript){Stop-Transcript|Out-Null}
    if($lock){$lock.Dispose()}
}
