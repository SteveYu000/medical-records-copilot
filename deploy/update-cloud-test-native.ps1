# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only
[CmdletBinding()]
param(
    [Parameter(Mandatory=$true)][string]$ProjectRoot,
    [Parameter(Mandatory=$true)][ValidatePattern('^[0-9a-f]{40,64}-[0-9a-f]{8}$')][string]$ReleaseId,
    [Parameter(Mandatory=$true)][ValidatePattern('^[0-9a-f]{64}$')][string]$ArchiveHash,
    [Parameter(Mandatory=$true)][ValidatePattern('^[0-9a-f]{64}$')][string]$FrontendHash
)
$ErrorActionPreference='Stop'
$ProgressPreference='SilentlyContinue'
$env:PYTHONUTF8='1'
$env:PYTHONUNBUFFERED='1'
[Console]::OutputEncoding=New-Object Text.UTF8Encoding($false)
Set-StrictMode -Version Latest
. (Join-Path $PSScriptRoot 'cloud-test-common.ps1')
. (Join-Path $PSScriptRoot 'dev-processes.ps1')
$ProjectRoot=[IO.Path]::GetFullPath($ProjectRoot).TrimEnd('\')
$control=Get-CloudChildPath $ProjectRoot '.deploy'
$config=Get-Content -LiteralPath (Join-Path $control 'config.json') -Raw -Encoding UTF8 | ConvertFrom-Json
if($config.Environment -ne 'cloud-test' -or $config.Runtime -ne 'native' -or $config.ProjectRoot -ine $ProjectRoot) { throw 'Cloud test native configuration mismatch.' }
$source=[IO.Path]::GetFullPath($config.SourceRoot).TrimEnd('\')
if(-not $source.StartsWith($ProjectRoot+'\',[StringComparison]::OrdinalIgnoreCase) -and $source -ine $ProjectRoot) { throw 'SourceRoot is outside the project.' }
$incoming=Get-CloudChildPath $control "incoming/$ReleaseId"
$release=Get-CloudChildPath $control "releases/$ReleaseId"
$backups=Get-CloudChildPath $control "backups/$ReleaseId"
$helper=Join-Path $PSScriptRoot 'cloud_test_release.py'
$sourcePython=Join-Path $source '.venv\Scripts\python.exe'
$wrapperHash='05b82d46ad331cc16bdc00de5c6332c1ef818df8ceefcd49c726553209b3a0da'
foreach($item in @(@{Name='source.zip';Hash=$ArchiveHash},@{Name='frontend.zip';Hash=$FrontendHash},@{Name='WinSW-x64.exe';Hash=$wrapperHash})) {
 if((Get-FileHash -LiteralPath (Join-Path $incoming $item.Name) -Algorithm SHA256).Hash.ToLowerInvariant() -ne $item.Hash) { throw "Checksum mismatch: $($item.Name)" }
}
foreach($port in @($config.ApiPort,$config.RagPort,$config.PublicPort)) { if([int]$port -lt 1 -or [int]$port -gt 65535) { throw 'Invalid listener port.' } }
if($config.ServicePrefix -notmatch '^[A-Za-z0-9_-]+$') { throw 'Invalid service prefix.' }
$services=Get-CloudChildPath $control 'services'
$logs=Get-CloudChildPath $control 'logs'
$run=Get-CloudChildPath $control 'run'
foreach($directory in @($services,$logs,$run,$backups)) { New-Item -ItemType Directory -Path $directory -Force | Out-Null }
Protect-CloudBackupDirectory $backups
$lock=$null
$maintenance=$false
$migration=$false
$legacyEnabled=$false
$previouslyRunning=@()
$roles=@('Rag','Api','Worker','Web')
foreach($role in $roles) {
 $id=$config.ServicePrefix+$role
 $registered=Get-CimInstance Win32_Service -Filter "Name='$id'"
 if($registered -and $registered.PathName.Trim('"') -ine (Join-Path $services ($role.ToLowerInvariant()+'.exe'))) { throw "Unrelated service owns $id" }
}

function Grant-CloudAccess([string]$Path,[string]$Rights) {
 Invoke-CheckedCommand 'icacls.exe' @($Path,'/grant',('*S-1-5-19:'+$Rights))
}
function Get-NativeLegacyProcesses([string]$SourceRoot,[string]$NginxExecutable,[object[]]$Processes) {
 $owned=@(Find-ProjectDevProcesses -ProjectRoot $SourceRoot -Processes $Processes)
 $nginxRootIds=@($Processes | Where-Object {$_.ExecutablePath -eq $NginxExecutable} | ForEach-Object {[int]$_.ProcessId})
 return @($owned + @(Select-DevProcessTree -Processes $Processes -RootIds $nginxRootIds))
}
function Wait-NativeReady([string]$Name,[string]$Url,[int]$Seconds=150) {
 $timer=[Diagnostics.Stopwatch]::StartNew()
 do {
  try { $r=Invoke-RestMethod -Uri $Url -TimeoutSec 5; if(($r.PSObject.Properties.Name -contains 'ok' -and $r.ok -eq $true) -or ($r.PSObject.Properties.Name -contains 'status' -and $r.status -eq 'ok')) { Write-Output "$Name ready";return } } catch {}
  Start-Sleep -Milliseconds 1000
 } while($timer.Elapsed.TotalSeconds -lt $Seconds)
 throw "$Name readiness timeout: $Url"
}
function New-CloudService([string]$Role,[string]$Executable,[string]$Arguments,[string]$Directory) {
 $id=$config.ServicePrefix+$Role
 $exe=Join-Path $services ($Role.ToLowerInvariant()+'.exe')
 $xmlPath=[IO.Path]::ChangeExtension($exe,'.xml')
 $existing=Get-CimInstance Win32_Service -Filter "Name='$id'"
 if($existing -and $existing.PathName.Trim('"') -ine $exe) { throw "Unrelated service owns $id" }
 if(Test-Path -LiteralPath $xmlPath) { Copy-Item -LiteralPath $xmlPath -Destination (Join-Path $backups ($Role+'.xml')) }
 if(-not (Test-Path -LiteralPath $exe)) { Copy-Item -LiteralPath (Join-Path $incoming 'WinSW-x64.exe') -Destination $exe }
 $doc=New-Object Xml.XmlDocument
 $service=$doc.CreateElement('service');$null=$doc.AppendChild($service)
 $values=[ordered]@{id=$id;name=('Medical Records Cloud Test '+$Role);description=('Medical Records Copilot cloud test '+$Role+' managed by publish-test.ps1.');executable=$Executable;arguments=$Arguments;workingdirectory=$Directory;startmode='Automatic';delayedAutoStart='true';hidewindow='true';stoptimeout='60 sec';logpath=(Join-Path $logs $Role)}
 foreach($key in $values.Keys) { $node=$doc.CreateElement($key);$node.InnerText=[string]$values[$key];$null=$service.AppendChild($node) }
 foreach($key in @('PYTHONUTF8','PYTHONUNBUFFERED')) { $node=$doc.CreateElement('env');$node.SetAttribute('name',$key);$node.SetAttribute('value','1');$null=$service.AppendChild($node) }
 $failure=$doc.CreateElement('onfailure');$failure.SetAttribute('action','restart');$failure.SetAttribute('delay','10 sec');$null=$service.AppendChild($failure)
 $log=$doc.CreateElement('log');$log.SetAttribute('mode','roll-by-size');foreach($pair in @(@('sizeThreshold','10240'),@('keepFiles','8'))) { $n=$doc.CreateElement($pair[0]);$n.InnerText=$pair[1];$null=$log.AppendChild($n) };$null=$service.AppendChild($log)
 $account=$doc.CreateElement('serviceaccount');foreach($pair in @(@('domain','NT AUTHORITY'),@('user','LocalService'))) { $n=$doc.CreateElement($pair[0]);$n.InnerText=$pair[1];$null=$account.AppendChild($n) };$null=$service.AppendChild($account)
 if($Role -eq 'Web') {
  $n=$doc.CreateElement('stopexecutable');$n.InnerText=$Executable;$null=$service.AppendChild($n)
  $n=$doc.CreateElement('stoparguments');$n.InnerText=('-p "'+$config.NginxRoot.Replace('\','/')+'/" -c "'+(Join-Path $release 'nginx-cloud-test.conf').Replace('\','/')+'" -s quit');$null=$service.AppendChild($n)
 }
 $doc.Save($xmlPath)
 if(-not $existing) { Invoke-CheckedCommand $exe @('install') }
 # Also finalize SCM properties if an earlier installation stopped part way through.
 Invoke-CheckedCommand 'sc.exe' @('description',$id,[string]$values.description)
 Invoke-CheckedCommand 'sc.exe' @('config',$id,'start=','delayed-auto')
 Invoke-CheckedCommand 'sc.exe' @('failure',$id,'reset=','86400','actions=','restart/10000/restart/10000/restart/10000')
 Invoke-CheckedCommand 'sc.exe' @('failureflag',$id,'1')
}

try {
 $lock=[IO.File]::Open((Join-Path $control 'deploy.lock'),'OpenOrCreate','ReadWrite','None')
 Start-Transcript -Path (Join-Path $logs ($ReleaseId+'.log')) | Out-Null
 Write-Output "Preparing native release $ReleaseId"
 Invoke-CheckedCommand $sourcePython @('-X','utf8',$helper,'extract',(Join-Path $incoming 'source.zip'),$release)
 $manifest=Get-Content -LiteralPath (Join-Path $release 'release-manifest.json') -Raw -Encoding UTF8 | ConvertFrom-Json
 if($manifest.commit -ne $ReleaseId.Split('-')[0]) { throw 'Commit mismatch.' }
 Invoke-CheckedCommand $sourcePython @('-X','utf8',$helper,'frontend-extract',(Join-Path $incoming 'frontend.zip'),(Join-Path $release 'frontend/dist'))
 $python=Join-Path $release '.venv\Scripts\python.exe'
 $ragPython=Join-Path $release '.rag-venv\Scripts\python.exe'
 Invoke-CheckedCommand $config.BasePython @('-m','venv',(Join-Path $release '.venv'))
 Invoke-CheckedCommand $config.BasePython @('-m','venv',(Join-Path $release '.rag-venv'))
 # Keep the on-disk Chroma/Kuzu format compatible with the running knowledge store.
 $installedJson=& $sourcePython -m pip list --format=json --disable-pip-version-check
 if($LASTEXITCODE -ne 0) { throw 'Cannot inventory existing retrieval dependency versions.' }
 $constraints=Join-Path $release 'rag-constraints.txt'
 $versions=@(foreach($package in ($installedJson | ConvertFrom-Json)) { $package.name+'=='+$package.version })
 [IO.File]::WriteAllLines($constraints,[string[]]$versions,(New-Object Text.UTF8Encoding($false)))
 $wheelhouse=Join-Path $control 'wheels'
 if(Test-Path -LiteralPath $wheelhouse) {
  $env:PIP_FIND_LINKS=$wheelhouse
  $offline=$true
  foreach($probe in @(
   @{Python=$python;Args=@('-r',(Join-Path $release 'backend/requirements.lock'))},
   @{Python=$ragPython;Args=@('-r',(Join-Path $release ('backend/app/modules/pdf检索/'+$config.RagRequirements)),'-c',$constraints)},
   @{Python=$python;Args=@('setuptools','wheel')}
  )) {
   $savedErrorPreference=$ErrorActionPreference
   try {
    $ErrorActionPreference='Continue'
    $probeOutput=& $probe.Python -m pip install --disable-pip-version-check --dry-run --no-index --find-links $wheelhouse @($probe.Args) 2>&1
    $probeExit=$LASTEXITCODE
   } finally { $ErrorActionPreference=$savedErrorPreference }
   if($probeExit -ne 0) { $offline=$false }
  }
  if($offline) { $env:PIP_NO_INDEX='1'; Write-Output 'Using verified-complete local dependency cache.' }
 }
 Invoke-CheckedCommand $python @('-m','pip','install','--disable-pip-version-check','-r',(Join-Path $release 'backend/requirements.lock'))
 Invoke-CheckedCommand $python @('-m','pip','install','--disable-pip-version-check','-e',(Join-Path $release 'backend'),'--no-deps')
 Invoke-CheckedCommand $ragPython @('-m','pip','install','--disable-pip-version-check','-c',$constraints,'-r',(Join-Path $release ('backend/app/modules/pdf检索/'+$config.RagRequirements)))
 # Prepare confidential files with restrictive permissions before copying any secrets.
 foreach($relative in @('backend/.env','.env','backend/app/modules/pdf检索/.env')) {
  $original=Join-Path $source $relative
  if(Test-Path -LiteralPath $original) {
   $dest=Join-Path $release $relative;[IO.File]::WriteAllBytes($dest,[byte[]]@())
   Invoke-CheckedCommand 'icacls.exe' @($dest,'/inheritance:r','/grant:r','*S-1-5-32-544:F','*S-1-5-18:F','*S-1-5-19:R')
  }
 }
 Invoke-CheckedCommand $python @('-X','utf8',$helper,'prepare',$source,$release,'--rag-port',[string]$config.RagPort)
 $sharedData=Join-Path $source 'backend/data'
 New-Item -ItemType Junction -Path (Join-Path $release 'backend/data') -Target $sharedData | Out-Null
 Grant-CloudAccess $release '(OI)(CI)RX'
 foreach($path in @($logs,$run,$sharedData,(Join-Path $source 'backend/app/modules/pdf检索/index'),(Join-Path $source 'backend/app/modules/pdf检索/uploads'),$config.RagStore)) {
  New-Item -ItemType Directory -Path $path -Force | Out-Null
  Grant-CloudAccess $path '(OI)(CI)M'
 }
 Push-Location (Join-Path $release 'backend')
 try { Invoke-CheckedCommand $python @('-X','utf8','-c','import app.main; import app.cli; import app.modules.reasonableness.scheduler') } finally { Pop-Location }
 Push-Location (Join-Path $release 'backend/app/modules/pdf检索')
 try { Invoke-CheckedCommand $ragPython @('-X','utf8','-c','import api') } finally { Pop-Location }
 $nginx=Join-Path $config.NginxRoot 'nginx.exe'
 $mime=(Join-Path $config.NginxRoot 'conf/mime.types').Replace('\','/')
 $webRoot=(Join-Path $release 'frontend/dist').Replace('\','/')
 $nginxPid=(Join-Path $run 'nginx.pid').Replace('\','/')
 $nginxLog=(Join-Path $logs 'nginx-error.log').Replace('\','/')
 $accessLog=(Join-Path $logs 'nginx-access.log').Replace('\','/')
 $nginxConfig=@'
worker_processes 1;
pid "__PID__";
error_log "__ERROR__";
events { worker_connections 1024; }
http {
 include "__MIME__";
 default_type application/octet-stream;
 access_log "__ACCESS__";
 sendfile on;
 client_max_body_size 40m;
 client_body_temp_path "__RUN__/client";
 proxy_temp_path "__RUN__/proxy";
 fastcgi_temp_path "__RUN__/fastcgi";
 uwsgi_temp_path "__RUN__/uwsgi";
 scgi_temp_path "__RUN__/scgi";
 server {
  listen __PORT__;
  server_name _;
  root "__ROOT__";
  index index.html;
  location /api/ {
   proxy_pass http://127.0.0.1:__API__;
   proxy_http_version 1.1;
   proxy_set_header Host $host;
   proxy_set_header X-Real-IP $remote_addr;
   proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
   proxy_set_header X-Forwarded-Proto $scheme;
   proxy_read_timeout 300s;
   proxy_buffering off;
  }
  location / {
   try_files $uri $uri/ /index.html;
   add_header X-Content-Type-Options nosniff always;
   add_header Content-Security-Policy "default-src 'self'; script-src 'self' 'wasm-unsafe-eval'; worker-src 'self'; connect-src 'self'; media-src 'self'; style-src 'self'; object-src 'none'; frame-ancestors 'none'" always;
  }
 }
}
'@
 foreach($pair in @(@('__PID__',$nginxPid),@('__ERROR__',$nginxLog),@('__MIME__',$mime),@('__ACCESS__',$accessLog),@('__PORT__',[string]$config.PublicPort),@('__ROOT__',$webRoot),@('__API__',[string]$config.ApiPort),@('__RUN__',$run.Replace('\','/')))) { $nginxConfig=$nginxConfig.Replace($pair[0],$pair[1]) }
 $nginxConfPath=Join-Path $release 'nginx-cloud-test.conf'
 [IO.File]::WriteAllText($nginxConfPath,$nginxConfig,(New-Object Text.UTF8Encoding($false)))
 Invoke-CheckedCommand $nginx @('-p',($config.NginxRoot.Replace('\','/')+'/'),'-c',$nginxConfPath,'-t')
 $task=Get-ScheduledTask -TaskName $config.LegacyTask -ErrorAction SilentlyContinue
 if($task) {
  if(-not @($task.Actions | Where-Object {$_.Arguments -like ('*'+$source+'*start-server.ps1*')})) { throw 'Legacy task does not belong to this source project.' }
  $legacyEnabled=($task.State -ne 'Disabled')
  Export-ScheduledTask -TaskName $config.LegacyTask | Set-Content -LiteralPath (Join-Path $backups 'legacy-task.xml') -Encoding UTF8
  Disable-ScheduledTask -TaskName $config.LegacyTask | Out-Null
 }
 $maintenance=$true
 foreach($role in @('Web','Worker','Api','Rag')) { $svc=Get-Service -Name ($config.ServicePrefix+$role) -ErrorAction SilentlyContinue; if($svc) { if($svc.Status -eq 'Running') { $previouslyRunning+=$role }; Stop-Service -InputObject $svc; $svc.WaitForStatus('Stopped',[TimeSpan]::FromSeconds(90)) } }
 $processes=@(Get-CimInstance Win32_Process)
 $owned=@(Get-NativeLegacyProcesses -SourceRoot $source -NginxExecutable $nginx -Processes $processes)
 Stop-DevProcessRecords -Records @(ConvertTo-DevProcessRecords $owned)
 # Refuse to take ports owned by any unrecognized application.
 $occupied=@(Get-NetTCPConnection -State Listen -ErrorAction SilentlyContinue | Where-Object {$_.LocalPort -in @($config.PublicPort,$config.ApiPort,$config.RagPort)})
 if($occupied.Count) { throw 'A configured port remains occupied by an unrelated process.' }
 Invoke-CheckedCommand $python @('-X','utf8',$helper,'counts',(Join-Path $release 'backend'),(Join-Path $backups 'record-counts.json'))
 Invoke-CheckedCommand $python @('-X','utf8',$helper,'backup',(Join-Path $release 'backend'),$backups,'--pg-dump',[string]$config.PgDump)
 $migration=$true
 Push-Location (Join-Path $release 'backend')
 try { Invoke-CheckedCommand $python @('-m','alembic','upgrade','head') } finally { Pop-Location }
 Invoke-CheckedCommand $python @('-X','utf8',$helper,'counts',(Join-Path $release 'backend'),(Join-Path $backups 'record-counts.json'),'--verify')
 New-CloudService 'Api' $python ("-m uvicorn app.main:app --host 127.0.0.1 --port $($config.ApiPort) --proxy-headers --forwarded-allow-ips=127.0.0.1") (Join-Path $release 'backend')
 New-CloudService 'Worker' $python '-m app.cli worker' (Join-Path $release 'backend')
 New-CloudService 'Rag' $ragPython ("-m uvicorn api:app --host 127.0.0.1 --port $($config.RagPort)") (Join-Path $release 'backend/app/modules/pdf检索')
 New-CloudService 'Web' $nginx ('-p "'+$config.NginxRoot.Replace('\','/')+'/" -c "'+$nginxConfPath.Replace('\','/')+'" -g "daemon off;"') $config.NginxRoot
 foreach($role in $roles) { Start-Service -Name ($config.ServicePrefix+$role) }
 Wait-NativeReady 'API' "http://127.0.0.1:$($config.ApiPort)/api/health/ready"
 Wait-NativeReady 'RAG' "http://127.0.0.1:$($config.RagPort)/health"
 $search=Invoke-RestMethod -Uri "http://127.0.0.1:$($config.RagPort)/search" -Method Post -ContentType 'application/json' -Body ([Text.Encoding]::UTF8.GetBytes('{"query":"病历书写","topk":1}')) -TimeoutSec 180
 if($search.count -lt 1) { throw 'Knowledge retrieval smoke test returned no matches.' }
 Wait-NativeReady 'Web proxy' "http://127.0.0.1:$($config.PublicPort)/api/health/ready"
 $page=Invoke-WebRequest -UseBasicParsing -Uri "http://127.0.0.1:$($config.PublicPort)/" -TimeoutSec 20
 if($page.StatusCode -ne 200 -or $page.Content -notmatch '<html') { throw 'Frontend smoke test failed.' }
 foreach($role in $roles) { if((Get-Service -Name ($config.ServicePrefix+$role)).Status -ne 'Running') { throw "$role service stopped during verification." } }
 @{Commit=$manifest.commit;Release=$release;Backup=$backups;TestUrl=$config.TestUrl;Runtime='native';PublishedAt=[DateTime]::UtcNow.ToString('o')} | ConvertTo-Json | Set-Content -LiteralPath (Join-Path $control 'current.json') -Encoding UTF8
 Write-Output "Published $($manifest.commit) at $($config.TestUrl); existing database retained."
} catch {
 if($migration) { foreach($role in @('Web','Worker','Api','Rag')) { Stop-Service -Name ($config.ServicePrefix+$role) -ErrorAction SilentlyContinue }; Write-Warning "Migration began; automatic rollback is disabled. Database backup: $backups" }
 elseif($maintenance) {
  foreach($role in @('Rag','Api','Worker','Web')) { if($role -in $previouslyRunning) { Start-Service -Name ($config.ServicePrefix+$role) -ErrorAction Continue } }
  if($legacyEnabled) { Enable-ScheduledTask -TaskName $config.LegacyTask | Out-Null; Start-ScheduledTask -TaskName $config.LegacyTask }
 }
 throw
} finally {
 if($lock) { Stop-Transcript -ErrorAction SilentlyContinue | Out-Null; $lock.Dispose() }
}
