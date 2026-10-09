from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.errors import fail
from app.modules.audit.service import audit
from app.modules.documents.models import ClinicalDocument, DocumentRevision
from app.modules.documents.schemas import DocumentCreate, DocumentSave
from app.modules.documents.service import (
    TEMPLATES,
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
    return [{"id": d.id, "document_type": d.document_type, "revision": d.revision, "updated_at": d.updated_at}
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
            "author_id": revision.author_id, "created_at": revision.created_at}


@router.put("/documents/{document_id}")
def save(document_id: str, body: DocumentSave, user: User = Depends(current_user),
         db: Session = Depends(get_db, scope="function")):
    return save_document(db, user, document_id, body)
