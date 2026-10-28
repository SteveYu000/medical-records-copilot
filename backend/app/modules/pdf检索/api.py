# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""pdf检索 · HTTP 接口（FastAPI，API 嵌入模式）。

提供混合检索、Markdown 增量入库；稠密向量与可选重排均调用硅基流动 API。
在线微调与本地模型发布在 API 模式下不可用（返回 501）。

启动：
    uvicorn api:app --reload --port 8077        # 在 app/modules/pdf检索 目录下
接口：
    GET  /health
    GET  /manifest
    POST /search            {query, topk?, doc?}
    POST /search/batch      {queries[], topk?, doc?}
    POST /embed             {texts[]}
    POST /ingest            上传文件（multipart，字段 file）
    POST /finetune          501（API 模式不支持本地微调）
    GET  /finetune          空任务列表
    GET  /releases          空发布列表
"""

from __future__ import annotations

import json
import sys
import threading
from pathlib import Path

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

SCRIPTS = Path(__file__).resolve().parent / "scripts"
sys.path.insert(0, str(SCRIPTS))
MODULE_DIR = Path(__file__).resolve().parent

from common import load_config, resolve_path  # noqa: E402
from search import SearchResources, run_search, run_search_many  # noqa: E402

app = FastAPI(title="pdf检索 API", version="0.1.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

CONSOLE_HTML = Path(__file__).resolve().parent / "console.html"

_cfg = load_config()
_index_dir = resolve_path(_cfg, "index_dir")
_uploads = resolve_path(_cfg, "uploads_dir")
_uploads.mkdir(parents=True, exist_ok=True)

_resources: SearchResources | None = None
_lock = threading.Lock()


def get_resources(force: bool = False) -> SearchResources:
    global _resources
    with _lock:
        if _resources is None or force:
            _resources = SearchResources(_cfg, _index_dir)
        return _resources


class SearchRequest(BaseModel):
    query: str
    topk: int | None = None
    doc: str | None = None
    min_score: float | None = None  # 稠密相似度阈值（cosine）；低于阈值的命中被丢弃


class BatchSearchRequest(BaseModel):
    queries: list[str] = Field(min_length=1, max_length=64)
    topk: int | None = None
    doc: str | None = None
    min_score: float | None = None


class EmbedRequest(BaseModel):
    texts: list[str]  # 返回归一化向量的文本（用于二级检索的相关度过滤）


class FinetuneRequest(BaseModel):
    max_pairs: int = 2000
    eval_pairs: int = 200
    epochs: int = 1
    max_steps: int = 0
    batch_size: int = 8
    lr: float = 2e-5
    max_length: int = 128
    version: str | None = None
    activate: bool = False


@app.get("/", include_in_schema=False)
def console() -> FileResponse:
    """返回服务控制台页面（单文件 HTML）。"""
    return FileResponse(CONSOLE_HTML)


@app.get("/health")
def health() -> dict:
    manifest = {}
    mp = _index_dir / "manifest.json"
    if mp.is_file():
        manifest = json.loads(mp.read_text(encoding="utf-8"))
    return {
        "status": "ok",
        "index_dir": str(_index_dir),
        "manifest": manifest,
        "embedding_provider": _cfg.get("embedding_provider"),
        "embedding_model": _cfg.get("embedding_model_id"),
        "embedding_api_base": _cfg.get("embedding_api_base"),
    }


@app.get("/manifest")
def manifest() -> dict:
    mp = _index_dir / "manifest.json"
    return json.loads(mp.read_text(encoding="utf-8")) if mp.is_file() else {}


@app.post("/search")
def search(req: SearchRequest) -> dict:
    try:
        resources = get_resources()
    except Exception as exc:  # 索引未建好等
        raise HTTPException(status_code=503, detail=f"资源未就绪：{exc}")
    try:
        results = run_search(resources, req.query, req.topk, req.doc, req.min_score)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"检索失败：{exc}")
    return {"query": req.query, "model": resources.model_id, "count": len(results),
            "min_score": req.min_score, "results": results}


@app.post("/search/batch")
def search_batch(req: BatchSearchRequest) -> dict:
    try:
        resources = get_resources()
    except Exception as exc:  # 索引未建好等
        raise HTTPException(status_code=503, detail=f"资源未就绪：{exc}")
    try:
        results = run_search_many(resources, req.queries, req.topk, req.doc, req.min_score)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"检索失败：{exc}")
    return {"model": resources.model_id, "count": len(results), "results": results}


@app.post("/embed")
def embed(req: EmbedRequest) -> dict:
    """文本向量（硅基流动 bge-m3，已 L2 归一化）；供二级检索按 cosine 过滤网络摘要。"""
    texts = [t for t in req.texts if t and t.strip()]
    if not texts:
        return {"model": None, "dim": 0, "vectors": []}
    try:
        resources = get_resources()
    except Exception as exc:  # 索引未建好等
        raise HTTPException(status_code=503, detail=f"资源未就绪：{exc}")
    try:
        vectors = resources.encoder.encode(texts)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"向量服务调用失败：{exc}")
    return {"model": resources.model_id, "dim": len(vectors[0]) if len(vectors) else 0,
            "vectors": [[float(x) for x in vector] for vector in vectors]}


@app.post("/ingest")
async def ingest(file: UploadFile = File(...)) -> dict:
    from ingest import ingest_markdown, load_chunker

    if not file.filename or not file.filename.lower().endswith(".md"):
        raise HTTPException(status_code=400, detail="仅支持 .md 文件")
    dest = _uploads / Path(file.filename).name
    dest.write_bytes(await file.read())
    try:
        chunker = load_chunker()
        info = ingest_markdown(_cfg, _index_dir, dest, chunker=chunker, doc_id=Path(file.filename).stem)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"入库失败：{exc}")
    get_resources(force=True)  # BM25/父块表已变化，刷新缓存
    return {"status": "ok", **info, "saved": str(dest)}


@app.post("/finetune")
def start_finetune(req: FinetuneRequest) -> dict:
    raise HTTPException(
        status_code=501,
        detail="API 嵌入模式不支持在线微调；需要本地微调请使用 end-debug 的 bge-m3 流程",
    )


@app.get("/finetune")
def list_jobs() -> dict:
    return {"jobs": [], "supported": False}


@app.get("/finetune/{job_id}")
def get_job(job_id: str) -> dict:
    raise HTTPException(status_code=404, detail="API 嵌入模式不支持在线微调")


@app.get("/releases")
def list_releases() -> dict:
    return {"active": None, "releases": {}, "supported": False}


@app.post("/releases/{version}/activate")
def activate_release(version: str) -> dict:
    raise HTTPException(status_code=501, detail="API 嵌入模式不支持本地模型发布/激活")


@app.post("/releases/rollback")
def rollback_release() -> dict:
    raise HTTPException(status_code=501, detail="API 嵌入模式不支持本地模型发布/回滚")
