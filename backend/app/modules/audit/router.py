# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.modules.audit.models import AuditEvent
from app.modules.identity.models import User
from app.modules.identity.service import admin_user

router = APIRouter(prefix="/audit", tags=["audit"])


@router.get("")
def events(q: str = Query("", max_length=80), action: str = Query("", max_length=80),
           target_type: str = Query("", max_length=40), target_id: str = Query("", max_length=36),
           since: float | None = Query(None, ge=0), until: float | None = Query(None, ge=0),
           limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0),
           _admin: User = Depends(admin_user),
           db: Session = Depends(get_db, scope="function")):
    conditions = []
    term = q.strip()
    if term:
        pattern = f"%{term}%"
        conditions.append(or_(User.username.ilike(pattern), User.name.ilike(pattern)))
    if action.strip():
        conditions.append(AuditEvent.action == action.strip())
    if target_type.strip():
        conditions.append(AuditEvent.target_type == target_type.strip())
    if target_id.strip():
        conditions.append(AuditEvent.target_id == target_id.strip())
    if since is not None:
        conditions.append(AuditEvent.created_at >= since)
    if until is not None:
        conditions.append(AuditEvent.created_at <= until)

    joined = select(AuditEvent, User).outerjoin(User, User.id == AuditEvent.actor_id).where(*conditions)
    total = db.scalar(select(func.count()).select_from(AuditEvent)
                      .outerjoin(User, User.id == AuditEvent.actor_id).where(*conditions)) or 0
    rows = db.execute(joined.order_by(AuditEvent.created_at.desc()).offset(offset).limit(limit)).all()
    items = [{
        "id": event.id, "actor_id": event.actor_id,
        "actor_username": actor.username if actor else None,
        "actor_name": actor.name if actor else None,
        "action": event.action, "target_type": event.target_type, "target_id": event.target_id,
        "details": event.details or {}, "created_at": event.created_at,
    } for event, actor in rows]
    return {"items": items, "total": total, "limit": limit, "offset": offset}


@router.get("/actions")
def actions(_admin: User = Depends(admin_user),
            db: Session = Depends(get_db, scope="function")):
    return {"items": list(db.scalars(select(AuditEvent.action).distinct().order_by(AuditEvent.action)).all())}
