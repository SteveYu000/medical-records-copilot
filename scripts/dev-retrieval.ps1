# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

function Set-LocalRetrievalUrl {
    param([string]$EnvPath)
    $content = [System.IO.File]::ReadAllText($EnvPath)
    $entry = 'PDF_RETRIEVAL_URL=http://127.0.0.1:8077'
    $pattern = '(?m)^[ \t]*PDF_RETRIEVAL_URL[ \t]*=[^\r\n]*'
    if ([regex]::IsMatch($content, $pattern)) {
        $updated = [regex]::Replace($content, $pattern, $entry)
    } else {
        $updated = $content.TrimEnd("`r", "`n") + "`r`n" + $entry + "`r`n"
    }
    if ($updated -ne $content) {
        [System.IO.File]::WriteAllText($EnvPath, $updated, [System.Text.UTF8Encoding]::new($false))
    }
}

function Initialize-DevRetrieval {
    param([string]$ProjectRoot, [string]$BackendPython, [switch]$InstallDependencies)
    $ragRoot = Join-Path $ProjectRoot 'backend\app\modules\pdf检索'
    $dedicatedEnv = Join-Path $ProjectRoot 'work\rag-venv'
    $dedicatedPython = Join-Path $dedicatedEnv 'Scripts\python.exe'
    if (-not $env:RAG_EMBEDDING_PROVIDER) { $env:RAG_EMBEDDING_PROVIDER = 'local' }
    if ($env:RAG_EMBEDDING_PROVIDER -notin @('local', 'siliconflow')) { throw 'RAG_EMBEDDING_PROVIDER 必须为 local 或 siliconflow。' }
    if (-not $env:HF_HOME) { $env:HF_HOME = Join-Path $ProjectRoot 'work\huggingface' }
    if (-not $env:HF_HUB_DISABLE_XET) { $env:HF_HUB_DISABLE_XET = '1' }
    $probe = 'import chromadb, kuzu, jieba, rank_bm25, fastapi, uvicorn, httpx, multipart, dotenv'
    if ($env:RAG_EMBEDDING_PROVIDER -eq 'local') { $probe += '; import transformers, torch' }
    if (-not (Test-Path -LiteralPath (Join-Path $ragRoot 'api.py'))) { throw '缺少指南检索服务 api.py。' }
    if ($InstallDependencies) {
        $installPython = $env:RAG_PYTHON
        if (-not $installPython) {
            if (-not (Test-Path -LiteralPath $dedicatedPython)) {
                & $BackendPython -m venv $dedicatedEnv
                if ($LASTEXITCODE -ne 0) { throw '创建检索服务独立环境失败。' }
            }
            $installPython = $dedicatedPython
        }
        if (-not (Test-Path -LiteralPath $installPython)) { throw 'RAG_PYTHON 指向的解释器不存在。' }
        $requirements = if ($env:RAG_EMBEDDING_PROVIDER -eq 'local') { 'requirements-local.txt' } else { 'requirements.txt' }
        & $installPython -m pip install --prefer-binary -r (Join-Path $ragRoot $requirements) | Out-Host
        if ($LASTEXITCODE -ne 0) { throw '检索服务依赖安装失败。' }
    }
    $candidates = @($dedicatedPython, $BackendPython)
    if ($env:RAG_PYTHON) { $candidates = @($env:RAG_PYTHON) }
    $ragPython = $null
    foreach ($candidate in $candidates) {
        if (-not (Test-Path -LiteralPath $candidate)) { continue }
        & $candidate -c $probe 2>$null
        if ($LASTEXITCODE -eq 0) { $ragPython = $candidate; break }
    }
    if (-not $ragPython) {
        throw '指南检索依赖不完整。请运行 scripts/start-dev.ps1 -InstallDependencies（已有服务加 -Restart），或将 RAG_PYTHON 指向已安装检索依赖的解释器。'
    }
    # The HTTP health endpoint alone does not guarantee that a searchable index exists.
    Push-Location $ragRoot
    try {
        & $ragPython -c 'import sys; from pathlib import Path; sys.path.insert(0,"scripts"); from common import load_config,resolve_path,resolve_chroma_dir; c=load_config(); p=resolve_path(c,"index_dir"); sys.exit(0 if all((p/n).is_file() for n in ["manifest.json","parents.pkl","bm25_corpus.pkl","lexical.pkl"]) and resolve_chroma_dir(p).is_dir() else 1)'
        if ($LASTEXITCODE -ne 0) {
            Write-Host "首次启动：构建指南检索索引（编码方式 $env:RAG_EMBEDDING_PROVIDER，请等待）……"
            & $ragPython scripts/build_index.py | Out-Host
            if ($LASTEXITCODE -ne 0) { throw '指南索引构建失败；未启动新服务，请修复上述错误后重试。' }
        }
    } finally { Pop-Location }
    return $ragPython
}
