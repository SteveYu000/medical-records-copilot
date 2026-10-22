# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse
from starlette.concurrency import run_in_threadpool

from app.core.db import get_db
from app.modules.completion import service
from app.modules.completion.schemas import AcceptInput, CancelInput, CompletionContext, FeedbackInput
from app.modules.identity.service import current_user

router = APIRouter(tags=["completion"])


@router.post("/documents/{document_id}/completion/candidates")
async def candidates(document_id: str, body: CompletionContext, request: Request,
               user=Depends(current_user), db=Depends(get_db, scope="function")):
    # Commit before releasing the request-scoped session and starting remote I/O.
    def prepare():
        context, options = service.prepare_inference(db, user, document_id, body, "candidates")
        db.commit()
        db.close()
        return context, options
    context, options = await run_in_threadpool(prepare)
    return await service.infer(request, context, options, "candidates")


@router.post("/documents/{document_id}/completion/candidates/stream")
def candidates_stream(document_id: str, body: CompletionContext, request: Request,
                      user=Depends(current_user), db=Depends(get_db, scope="function")):
    context, options = service.prepare_inference(db, user, document_id, body, "candidates")
    return StreamingResponse(service.candidate_stream(request, context, options), media_type="application/x-ndjson",
                             headers={"X-Accel-Buffering": "no", "Cache-Control": "private, no-store"})


@router.post("/documents/{document_id}/completion/continuation")
def continuation(document_id: str, body: CompletionContext, request: Request,
                 user=Depends(current_user), db=Depends(get_db, scope="function")):
    context, options = service.prepare_inference(db, user, document_id, body, "continuation")
    return StreamingResponse(service.continuation_stream(request, context, options), media_type="application/x-ndjson",
                             headers={"X-Accel-Buffering": "no", "Cache-Control": "private, no-store"})


@router.post("/documents/{document_id}/completion/cancel")
def cancel(document_id: str, body: CancelInput, user=Depends(current_user), db=Depends(get_db, scope="function")):
    return service.cancel_session(db, user, document_id, body)


@router.delete("/documents/{document_id}/completion/{request_id}")
def cancel_request(document_id: str, request_id: str, user=Depends(current_user), db=Depends(get_db, scope="function")):
    return service.cancel_run(db, user, document_id, request_id)


@router.post("/documents/{document_id}/completion/{request_id}/accept")
def accept(document_id: str, request_id: str, body: AcceptInput,
           user=Depends(current_user), db=Depends(get_db, scope="function")):
    return service.accept_candidate(db, user, document_id, request_id, body.candidate_id)


@router.post("/documents/{document_id}/completion/{request_id}/feedback")
def record_feedback(document_id: str, request_id: str, body: FeedbackInput,
                    user=Depends(current_user), db=Depends(get_db, scope="function")):
    return service.feedback(db, user, document_id, request_id, body)

