# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError, OperationalError, TimeoutError

from app.core.config import get_settings
from app.core.db import all_models, session_factory
from app.modules.admin.router import router as admin
from app.modules.audio.router import router as audio
from app.modules.audit.router import router as audit
from app.modules.clinical_facts.router import router as clinical_facts
from app.modules.completion.router import router as completion
from app.modules.documents.router import router as documents
from app.modules.history.router import router as history
from app.modules.identity.router import router as identity
from app.modules.imaging import client as imaging_client
from app.modules.imaging.router import router as imaging
from app.modules.knowledge.router import router as knowledge
from app.modules.patients.router import router as patients
from app.modules.reasonableness.router import router as reasonableness
from app.modules.recordings.router import router as recordings
from app.modules.review.router import router as review
from app.modules.rounds.router import router as rounds
from app.modules.transcription.router import router as transcription

all_models()
app = FastAPI(title="智能病历 · 患者与查房录音", version="0.1.0", docs_url="/api/docs", openapi_url="/api/openapi.json")
for router in (identity, patients, rounds, recordings, audio, transcription, review, audit,
               clinical_facts, documents, completion, knowledge, reasonableness, history, imaging, admin):
    app.include_router(router, prefix="/api")


@app.middleware("http")
async def protect_browser_requests(request: Request, call_next):
    if request.method not in {"GET", "HEAD", "OPTIONS"}:
        origin = request.headers.get("origin")
        if request.headers.get("sec-fetch-site") == "cross-site" or (
            origin and origin not in get_settings().trusted_origins.split(",")
        ):
            return JSONResponse({"detail": {"message": "请求来源不受信任"}}, status_code=403)
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    if request.url.path.startswith("/api"):
        response.headers["Cache-Control"] = "private, no-store"
    return response


@app.exception_handler(IntegrityError)
async def conflict(request, error):
    return JSONResponse({"detail": {"message": "操作发生并发冲突，请查询当前状态后重试"}}, status_code=409)


@app.exception_handler(OperationalError)
@app.exception_handler(TimeoutError)
async def database_unavailable(request, error):
    logging.getLogger(__name__).error("Database unavailable (%s)", type(error).__name__)
    return JSONResponse({"detail": {"message": "数据库暂时不可用，请稍后重试"}},
                        status_code=503, headers={"Retry-After": "3"})


@app.get("/api/health/live", tags=["health"])
def live():
    return {"ok": True}


@app.get("/api/health/ready", tags=["health"])
def ready():
    with session_factory()() as db:
        db.execute(text("SELECT 1"))
    return {"ok": True}


@app.get("/api/config", tags=["config"])
def config():
    settings = get_settings()
    asr_model = settings.asr_model if settings.asr_provider == "qwen_flash" else ("demo" if settings.asr_provider == "demo" else "Qwen3-ASR（本地）")
    return {"asr_provider": settings.asr_provider, "asr_model": asr_model,
            "asr_api_configured": bool(settings.asr_api_key.strip() or settings.dashscope_api_key.strip()),
            "codec": "opus", "bitrate": 64000,
            "application": "voip", "signal": "voice", "channels": 1, "container": "ogg",
            "text_model_provider": settings.text_model_provider,
            "text_model_protocol": settings.text_model_protocol,
            "candidate_deadline_ms": settings.completion_candidate_timeout_ms,
            "completion_available": settings.text_model_provider == "http" and settings.text_model_protocol == "responses",
            "completion_local_enabled": settings.completion_local_enabled,
            "completion_stream_enabled": settings.completion_stream_enabled,
            "completion_corpus_enabled": settings.completion_corpus_enabled,
            "imaging": imaging_client.available(),
            "max_recording_seconds": settings.max_recording_seconds,
            "max_chunk_bytes": settings.max_chunk_bytes, "max_pending_bytes": 2 * 1024 * 1024}
