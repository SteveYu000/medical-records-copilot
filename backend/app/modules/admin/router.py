# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

from typing import Literal

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import delete, func, or_, select
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.errors import fail
from app.modules.admin.schemas import PasswordReset, UserCreate, UserUpdate
from app.modules.audit.service import audit
from app.modules.identity.models import LoginSession, User
from app.modules.identity.service import COOKIE_NAME, admin_user, hash_password, token_hash, user_view

router = APIRouter(prefix="/admin", tags=["admin"])


def admin_view(user: User) -> dict:
    return {**user_view(user), "active": user.active}


def _revoke_sessions(db: Session, user_id: str, keep_token: str | None = None) -> None:
    statement = delete(LoginSession).where(LoginSession.user_id == user_id)
    if keep_token:
        statement = statement.where(LoginSession.token_hash != keep_token)
    db.execute(statement)


@router.get("/users")
def list_users(q: str = Query("", max_length=80),
               role: Literal["doctor", "admin"] | None = None,
               active: bool | None = None,
               offset: int = Query(0, ge=0),
               limit: int = Query(50, ge=1, le=200),
               _admin: User = Depends(admin_user),
               db: Session = Depends(get_db, scope="function")):
    conditions = []
    term = q.strip()
    if term:
        pattern = f"%{term}%"
        conditions.append(or_(User.username.ilike(pattern), User.name.ilike(pattern),
                              User.department.ilike(pattern)))
    if role is not None:
        conditions.append(User.role == role)
    if active is not None:
        conditions.append(User.active == active)
    total = db.scalar(select(func.count()).select_from(User).where(*conditions)) or 0
    users = db.scalars(select(User).where(*conditions).order_by(User.username).offset(offset).limit(limit)).all()
    return {"items": [admin_view(user) for user in users], "total": total}


@router.post("/users", status_code=201)
def create_user(body: UserCreate, admin: User = Depends(admin_user),
                db: Session = Depends(get_db, scope="function")):
    if db.scalar(select(User).where(User.username == body.username)):
        fail(409, "账号已存在")
    user = User(username=body.username, name=body.name, department=body.department,
                role=body.role, active=True, password_hash=hash_password(body.password))
    db.add(user)
    db.flush()
    audit(db, admin.id, "user_create", "user", user.id, username=user.username,
          name=user.name, department=user.department, role=user.role)
    return admin_view(user)


@router.patch("/users/{user_id}")
def update_user(user_id: str, body: UserUpdate, admin: User = Depends(admin_user),
                db: Session = Depends(get_db, scope="function")):
    user = db.get(User, user_id)
    if user is None:
        fail(404, "账号不存在")
    changes = body.model_dump(exclude_none=True)
    if not changes:
        fail(400, "没有可更新的字段")
    next_role = changes.get("role", user.role)
    next_active = changes.get("active", user.active)
    if user.id == admin.id and (next_role != "admin" or not next_active):
        fail(409, "不能停用自己或取消自己的管理员权限")
    if user.role == "admin" and user.active and (next_role != "admin" or not next_active):
        remaining = db.scalar(select(func.count()).select_from(User).where(
            User.role == "admin", User.active.is_(True), User.id != user.id)) or 0
        if remaining == 0:
            fail(409, "至少需要保留一个启用中的管理员")
    for field, value in changes.items():
        setattr(user, field, value)
    if not next_active:
        _revoke_sessions(db, user.id)
    audit(db, admin.id, "user_update", "user", user.id, changes=changes)
    db.flush()
    return admin_view(user)


@router.post("/users/{user_id}/password")
def reset_password(user_id: str, body: PasswordReset, request: Request,
                   admin: User = Depends(admin_user),
                   db: Session = Depends(get_db, scope="function")):
    user = db.get(User, user_id)
    if user is None:
        fail(404, "账号不存在")
    user.password_hash = hash_password(body.password)
    keep = token_hash(request.cookies.get(COOKIE_NAME, "")) if user.id == admin.id else None
    _revoke_sessions(db, user.id, keep)
    audit(db, admin.id, "user_password_reset", "user", user.id, username=user.username)
    return {"ok": True}
