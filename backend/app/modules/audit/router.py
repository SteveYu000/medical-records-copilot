from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.modules.audit.models import AuditEvent
from app.modules.identity.service import admin_user

router = APIRouter(prefix="/audit", tags=["audit"])


@router.get("", dependencies=[Depends(admin_user)])
def events(limit: int = Query(50, ge=1, le=100), offset: int = Query(0, ge=0),
           db: Session = Depends(get_db, scope="function")):
    return list(db.scalars(select(AuditEvent).order_by(AuditEvent.created_at.desc()).limit(limit).offset(offset)))
