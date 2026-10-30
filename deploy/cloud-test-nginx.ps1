# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

function Get-CloudNginxConfiguration {
    param($Config, [string]$Release, [string]$RunDirectory, [string]$LogDirectory)
    $control=Join-Path $Config.ProjectRoot '.deploy'
    $acme=Join-Path $control 'acme-webroot'
    $tls=$Config.PSObject.Properties.Name -contains 'Tls' -and $null -ne $Config.Tls -and $Config.Tls.Enabled
    $hostName='_'
    if($tls) {
        $hostName=[string]$Config.Tls.ServerName
        if($hostName -notmatch '^[A-Za-z0-9.-]+$') { throw 'Invalid TLS server name.' }
        if([int]$Config.Tls.Port -lt 1 -or [int]$Config.Tls.Port -gt 65535 -or [int]$Config.Tls.Port -eq [int]$Config.PublicPort) { throw 'Invalid TLS port.' }
    }
    $challenge=@'
  location ^~ /.well-known/acme-challenge/ {
   root "__ACME__";
   default_type text/plain;
   try_files $uri =404;
  }
'@
    $application=@'
  server_name __HOST__;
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
'@
    if($tls) {
        $redirectPort=''
        if([int]$Config.Tls.Port -ne 443) { $redirectPort=':'+([string]$Config.Tls.Port) }
        $redirect=$Config.Tls.PSObject.Properties.Name -notcontains 'RedirectHttp' -or $Config.Tls.RedirectHttp
        if($redirect) {
            $servers=" server {`n  listen __PORT__;`n  server_name __HOST__;`n"+$challenge+"`n  location / { return 308 https://__HOST__${redirectPort}`$request_uri; }`n }`n"
        } else {
            $servers=" server {`n  listen __PORT__;`n"+$challenge+"`n"+$application+"`n }`n"
        }
        $servers+=" server {`n  listen __TLS_PORT__ ssl default_server;`n  ssl_certificate `"__CERT__`";`n  ssl_certificate_key `"__KEY__`";`n  ssl_protocols TLSv1.2 TLSv1.3;`n  ssl_session_cache shared:MedicalTLS:10m;`n  ssl_session_timeout 1d;`n  ssl_session_tickets off;`n"+$application+"`n }"
    } else {
        $servers=" server {`n  listen __PORT__;`n"+$challenge+"`n"+$application+"`n }"
    }
    $template=@'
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
__SERVERS__
}
'@
    $values=[ordered]@{
        '__SERVERS__'=$servers; '__HOST__'=$hostName; '__PORT__'=[string]$Config.PublicPort;
        '__ROOT__'=(Join-Path $Release 'frontend/dist'); '__API__'=[string]$Config.ApiPort;
        '__ACME__'=$acme; '__PID__'=(Join-Path $RunDirectory 'nginx.pid');
        '__ERROR__'=(Join-Path $LogDirectory 'nginx-error.log'); '__ACCESS__'=(Join-Path $LogDirectory 'nginx-access.log');
        '__MIME__'=(Join-Path $Config.NginxRoot 'conf/mime.types'); '__RUN__'=$RunDirectory
    }
    if($tls) { $values['__TLS_PORT__']=[string]$Config.Tls.Port; $values['__CERT__']=[string]$Config.Tls.Certificate; $values['__KEY__']=[string]$Config.Tls.Key }
    foreach($name in $values.Keys) {
        $value=[string]$values[$name]
        if($name -ne '__SERVERS__' -and $value -match '["\r\n]') { throw 'Unsafe value in Nginx configuration.' }
        if($name -ne '__SERVERS__') { $value=$value.Replace('\','/') }
        $template=$template.Replace($name,$value)
    }
    return $template
}
