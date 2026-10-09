from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse
from starlette.concurrency import run_in_threadpool

from app.core.db import get_db
from app.modules.completion import service
from app.modules.completion.schemas import CancelInput, CompletionContext, FeedbackInput
from app.modules.identity.service import current_user

router = APIRouter(tags=["completion"])


@router.post("/documents/{document_id}/completion/candidates")
def candidates(document_id: str, body: CompletionContext, user=Depends(current_user), db=Depends(get_db, scope="function")):
    return service.base_candidates(db, user, document_id, body)


@router.post("/documents/{document_id}/completion/rank")
async def rank(document_id: str, body: CompletionContext, request: Request,
               user=Depends(current_user), db=Depends(get_db, scope="function")):
    # Commit before releasing the request-scoped session and starting remote I/O.
    def prepare():
        context, options = service.prepare_inference(db, user, document_id, body, "ranking")
        db.commit()
        db.close()
        return context, options
    context, options = await run_in_threadpool(prepare)
    return await service.infer(request, context, options, "ranking")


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


@router.post("/documents/{document_id}/completion/{request_id}/feedback")
def record_feedback(document_id: str, request_id: str, body: FeedbackInput,
                    user=Depends(current_user), db=Depends(get_db, scope="function")):
    return service.feedback(db, user, document_id, request_id, body)

