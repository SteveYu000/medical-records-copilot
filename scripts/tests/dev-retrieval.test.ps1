# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot '..\dev-retrieval.ps1')
$fixtureRoot = Join-Path ([System.IO.Path]::GetTempPath()) ('dev retrieval ' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $fixtureRoot | Out-Null
$envPath = Join-Path $fixtureRoot '.env'
try {
    foreach ($entry in @('', "PDF_RETRIEVAL_URL=`r`n", "PDF_RETRIEVAL_URL=http://old-service:9000`n")) {
        [System.IO.File]::WriteAllText($envPath, "DATABASE_URL=sqlite:///./data/dev.db`r`n# 保留注释`r`n" + $entry)
        Set-LocalRetrievalUrl -EnvPath $envPath
        $configured = [System.IO.File]::ReadAllText($envPath)
        if ($configured -notmatch '(?m)^PDF_RETRIEVAL_URL=http://127\.0\.0\.1:8077\r?$') { throw '未补齐本地检索地址。' }
        if ($configured -notmatch 'DATABASE_URL=sqlite:///./data/dev.db' -or $configured -notmatch '# 保留注释') {
            throw '更新检索地址时破坏了其他配置。'
        }
        Set-LocalRetrievalUrl -EnvPath $envPath
        if ([System.IO.File]::ReadAllText($envPath) -ne $configured) { throw '重复配置没有保持稳定。' }
    }
    $previousRagPython = $env:RAG_PYTHON
    try {
        $env:RAG_PYTHON = Join-Path $fixtureRoot 'missing-python.exe'
        $projectRoot = [System.IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..\..'))
        try {
            Initialize-DevRetrieval -ProjectRoot $projectRoot -BackendPython (Join-Path $projectRoot '.venv\Scripts\python.exe') | Out-Null
            throw '依赖缺失时意外继续启动。'
        } catch {
            if ($_.Exception.Message -notlike '指南检索依赖不完整*') { throw }
        }
    } finally { $env:RAG_PYTHON = $previousRagPython }
    Write-Output '通过：配置补齐、已有地址迁移、保留其他配置、重复执行及缺少依赖时明确失败。'
} finally {
    Remove-Item -LiteralPath $envPath -ErrorAction SilentlyContinue
    Remove-Item -LiteralPath $fixtureRoot
}
