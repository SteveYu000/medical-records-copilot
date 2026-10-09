from fastapi import APIRouter, Depends
from sqlalchemy import select

from app.core.db import get_db
from app.modules.identity.service import admin_user, current_user
from app.modules.terminology import service
from app.modules.terminology.models import TermEntry
from app.modules.terminology.schemas import TermCreate, TermDecision

router = APIRouter(tags=["terminology"])


@router.get("/terminology")
def metadata(user=Depends(current_user), db=Depends(get_db, scope="function")):
    return {"version": service.version(db), "model_ranking_allowed": True}


@router.get("/admin/terms")
def list_terms(user=Depends(admin_user), db=Depends(get_db, scope="function")):
    return {"version": service.version(db), "items": [service.term_view(t) for t in
        db.scalars(select(TermEntry).order_by(TermEntry.created_at.desc()).limit(500))]}


@router.post("/admin/terms", status_code=201)
def create(body: TermCreate, user=Depends(admin_user), db=Depends(get_db, scope="function")):
    return service.create_term(db, user, body)


@router.post("/admin/terms/{term_id}/decision")
def decide(term_id: str, body: TermDecision, user=Depends(admin_user), db=Depends(get_db, scope="function")):
    return service.decide_term(db, user, term_id, body)

