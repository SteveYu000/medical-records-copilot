# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""pdf检索 · HTTP 接口（FastAPI）。

提供混合检索、Markdown 增量入库、领域微调任务与发布/回滚接口，供 backend 或前端调用。

启动：
    uvicorn api:app --reload --port 8077        # 在 app/modules/pdf检索 目录下
接口：
    GET  /health
    GET  /manifest
    POST /search            {query, topk?, doc?}
    POST /search/batch      {queries[], topk?, doc?}
    POST /ingest            上传文件（multipart，字段 file）
    POST /finetune          {max_pairs?, max_steps?, epochs?, batch_size?, activate?} -> job
    GET  /finetune          列出任务
    GET  /finetune/{job_id} 查询任务
    GET  /releases          列出发布版本
    POST /releases/{version}/activate
    POST /releases/rollback
"""

from __future__ import annotations

import json
import sys
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

SCRIPTS = Path(__file__).resolve().parent / "scripts"
sys.path.insert(0, str(SCRIPTS))
MODULE_DIR = Path(__file__).resolve().parent

from common import (  # noqa: E402
    load_config,
    load_releases,
    resolve_path,
    save_releases,
)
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
_jobs: dict[str, dict] = {}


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
        "active_release": load_releases(_index_dir).get("active"),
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
    results = run_search(resources, req.query, req.topk, req.doc, req.min_score)
    return {"query": req.query, "model": resources.model_id, "count": len(results),
            "min_score": req.min_score, "results": results}


@app.post("/search/batch")
def search_batch(req: BatchSearchRequest) -> dict:
    try:
        resources = get_resources()
    except Exception as exc:  # 索引未建好等
        raise HTTPException(status_code=503, detail=f"资源未就绪：{exc}")
    results = run_search_many(resources, req.queries, req.topk, req.doc, req.min_score)
    return {"model": resources.model_id, "count": len(results), "results": results}


@app.post("/embed")
def embed(req: EmbedRequest) -> dict:
    """文本向量（bge-m3，已 L2 归一化）；供二级检索按 cosine 过滤网络摘要。"""
    texts = [t for t in req.texts if t and t.strip()]
    if not texts:
        return {"model": None, "dim": 0, "vectors": []}
    try:
        resources = get_resources()
    except Exception as exc:  # 索引未建好等
        raise HTTPException(status_code=503, detail=f"资源未就绪：{exc}")
    vectors = resources.encoder.encode(texts)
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


def _run_finetune(job_id: str, req: FinetuneRequest) -> None:
    from finetune import build_pairs, finetune, load_children, register_release

    job = _jobs[job_id]
    job["status"] = "running"
    try:
        base_model = get_resources().model_id
        chunk_source = resolve_path(_cfg, "chunk_source")
        children = load_children(chunk_source)
        all_pairs = build_pairs(children, None)
        eval_pool = all_pairs[: req.eval_pairs]
        eval_set = {p["positive"] for p in eval_pool}
        train_pool = [p for p in build_pairs(children, req.max_pairs, seed=1) if p["positive"] not in eval_set]
        version = req.version or datetime.now().strftime("ft%Y%m%d-%H%M%S")
        out_dir = _index_dir / "models" / version
        _model, metrics = finetune(
            base_model,
            train_pool or all_pairs[: req.max_pairs],
            out_dir,
            max_steps=req.max_steps,
            epochs=req.epochs,
            batch_size=req.batch_size,
            lr=req.lr,
            max_length=req.max_length,
            warmup_steps=10,
            save=True,
            eval_pairs=eval_pool,
        )
        register_release(_index_dir, version, out_dir, base_model, len(train_pool), metrics, req.activate)
        job.update(status="completed", version=version, metrics=metrics, model_dir=str(out_dir))
    except Exception as exc:  # noqa: BLE001
        job.update(status="failed", error=str(exc))


@app.post("/finetune")
def start_finetune(req: FinetuneRequest) -> dict:
    job_id = uuid.uuid4().hex[:12]
    _jobs[job_id] = {"id": job_id, "status": "queued", "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    threading.Thread(target=_run_finetune, args=(job_id, req), daemon=True).start()
    return {"job_id": job_id, "status": "queued"}


@app.get("/finetune")
def list_jobs() -> dict:
    return {"jobs": list(_jobs.values())}


@app.get("/finetune/{job_id}")
def get_job(job_id: str) -> dict:
    job = _jobs.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="未知任务")
    return job


@app.get("/releases")
def list_releases() -> dict:
    return load_releases(_index_dir)


@app.post("/releases/{version}/activate")
def activate_release(version: str) -> dict:
    data = load_releases(_index_dir)
    if version not in data["releases"]:
        raise HTTPException(status_code=404, detail="未知版本")
    for entry in data["releases"].values():
        if entry.get("status") == "active":
            entry["status"] = "released"
    data["releases"][version]["status"] = "active"
    data["releases"][version]["needs_reindex"] = True
    data["active"] = version
    save_releases(_index_dir, data)
    return {"status": "ok", "active": version, "note": "请运行 build_index.py 重建索引后再检索"}


@app.post("/releases/rollback")
def rollback_release() -> dict:
    data = load_releases(_index_dir)
    versions = list(data["releases"])
    if len(versions) < 2:
        raise HTTPException(status_code=400, detail="无历史版本可回滚")
    return activate_release(versions[-2])
