# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

from fastapi import APIRouter, Depends
from fastapi.responses import PlainTextResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.errors import fail
from app.modules.audit.service import audit
from app.modules.documents.models import ClinicalDocument, DocumentConfirmation, DocumentRevision
from app.modules.documents.schemas import (
    DocumentConfirm,
    DocumentCreate,
    DocumentOrganize,
    DocumentSave,
)
from app.modules.documents.service import (
    TEMPLATES,
    confirm_document,
    confirmation_view,
    create_document,
    document_view,
    require_document,
    save_document,
)
from app.modules.identity.models import User
from app.modules.identity.service import current_user
from app.modules.patients.service import require_encounter

router = APIRouter(tags=["documents"])


@router.get("/document-templates")
def templates(user: User = Depends(current_user)):
    return TEMPLATES


@router.get("/encounters/{encounter_id}/documents")
def listing(encounter_id: str, user: User = Depends(current_user), db: Session = Depends(get_db, scope="function")):
    require_encounter(db, user, encounter_id)
    audit(db, user.id, "document_list", "encounter", encounter_id)
    return [{"id": d.id, "document_type": d.document_type, "revision": d.revision, "updated_at": d.updated_at,
             "round_id": d.round_id}
            for d in db.scalars(select(ClinicalDocument).where(ClinicalDocument.encounter_id == encounter_id)
                               .order_by(ClinicalDocument.updated_at.desc()).limit(100))]


@router.post("/encounters/{encounter_id}/documents", status_code=201)
def create(encounter_id: str, body: DocumentCreate, user: User = Depends(current_user),
           db: Session = Depends(get_db, scope="function")):
    return create_document(db, user, encounter_id, body)


@router.get("/documents/{document_id}")
def read(document_id: str, user: User = Depends(current_user), db: Session = Depends(get_db, scope="function")):
    item = require_document(db, user, document_id)
    audit(db, user.id, "document_read", "document", document_id)
    return document_view(db, item)


@router.get("/documents/{document_id}/revisions/{number}")
def read_revision(document_id: str, number: int, user: User = Depends(current_user), db: Session = Depends(get_db, scope="function")):
    require_document(db, user, document_id)
    revision = db.scalar(select(DocumentRevision).where(DocumentRevision.document_id == document_id,
                                                       DocumentRevision.number == number))
    if not revision:
        fail(404, "病历修订不存在")
    audit(db, user.id, "document_revision_read", "document_revision", revision.id)
    return {"id": revision.id, "document_id": document_id, "number": revision.number,
            "snapshot_id": revision.snapshot_id, "sections": revision.sections,
            "pending_note": revision.pending_note, "author_id": revision.author_id, "created_at": revision.created_at}


@router.put("/documents/{document_id}")
def save(document_id: str, body: DocumentSave, user: User = Depends(current_user),
         db: Session = Depends(get_db, scope="function")):
    return save_document(db, user, document_id, body)


@router.post("/documents/{document_id}/confirm")
def confirm(document_id: str, body: DocumentConfirm, user: User = Depends(current_user),
            db: Session = Depends(get_db, scope="function")):
    return confirm_document(db, user, document_id, body)


@router.post("/documents/{document_id}/organize")
def organize(document_id: str, body: DocumentOrganize, user: User = Depends(current_user),
             db: Session = Depends(get_db, scope="function")):
    from app.modules.documents.generation import run

    return run(db, user, document_id, body)


@router.get("/documents/{document_id}/confirmations")
def confirmations(document_id: str, user: User = Depends(current_user),
                  db: Session = Depends(get_db, scope="function")):
    require_document(db, user, document_id)
    audit(db, user.id, "document_confirmation_list", "document", document_id)
    return [confirmation_view(c) for c in db.scalars(select(DocumentConfirmation)
        .where(DocumentConfirmation.document_id == document_id).order_by(DocumentConfirmation.created_at.desc()).limit(100))]


@router.get("/documents/{document_id}/confirmations/{confirmation_id}/export")
def export(document_id: str, confirmation_id: str, user: User = Depends(current_user),
           db: Session = Depends(get_db, scope="function")):
    require_document(db, user, document_id)
    item = db.get(DocumentConfirmation, confirmation_id)
    if not item or item.document_id != document_id:
        fail(404, "确认版本不存在")
    audit(db, user.id, "document_export", "document_confirmation", item.id)
    return PlainTextResponse(item.export_text, headers={
        "Content-Disposition": f'attachment; filename="NeuroNote_{item.id}_v{item.revision}.txt"',
        "Cache-Control": "private, no-store"})
