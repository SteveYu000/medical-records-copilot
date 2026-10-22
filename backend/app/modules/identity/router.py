# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

import secrets
import time

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.db import get_db
from app.core.errors import fail
from app.modules.audit.service import audit
from app.modules.identity.models import LoginSession, LoginThrottle, User
from app.modules.identity.service import COOKIE_NAME, current_user, token_hash, user_view, verify_password

router = APIRouter(prefix="/auth", tags=["identity"])


class LoginInput(BaseModel):
    username: str = Field(min_length=1, max_length=80)
    password: str = Field(min_length=1, max_length=200)


@router.post("/login")
def login(body: LoginInput, request: Request, response: Response, db: Session = Depends(get_db, scope="function")):
    # Shared database throttle; trusted proxy must set the actual client address.
    now = time.time()
    key = token_hash(f"{request.client.host if request.client else 'unknown'}:{body.username}")
    throttle = db.scalar(select(LoginThrottle).where(LoginThrottle.key == key).with_for_update())
    if throttle is None:
        throttle = LoginThrottle(key=key, attempts=0, reset_at=now + 300)
        db.add(throttle)
    if throttle.reset_at <= now:
        throttle.attempts, throttle.reset_at = 0, now + 300
    if throttle.attempts >= 10:
        fail(429, "登录尝试过多，请稍后重试")
    throttle.attempts += 1
    user = db.scalar(select(User).where(User.username == body.username))
    # Fixed valid hash for timing equalization of missing users.
    fallback = "pbkdf2_sha256$600000$" + "00" * 16 + "$" + "00" * 32
    valid = verify_password(body.password, user.password_hash if user else fallback)
    if not user or not valid or not user.active:
        db.commit()  # Persist failed attempts despite the following HTTP exception.
        fail(401, "账号或密码错误")
    throttle.attempts = 0
    token = secrets.token_urlsafe(32)
    settings = get_settings()
    db.add(LoginSession(token_hash=token_hash(token), user_id=user.id,
                        expires_at=now + settings.session_hours * 3600,
                        idle_until=now + settings.session_idle_seconds))
    audit(db, user.id, "login", "user", user.id)
    response.set_cookie(COOKIE_NAME, token, httponly=True, secure=settings.cookie_secure,
                        samesite="strict", max_age=settings.session_hours * 3600, path="/api")
    return user_view(user)


@router.get("/me")
def me(user: User = Depends(current_user)):
    return user_view(user)


@router.post("/logout")
def logout(request: Request, response: Response, user: User = Depends(current_user),
           db: Session = Depends(get_db, scope="function")):
    login = db.scalar(select(LoginSession).where(
        LoginSession.token_hash == token_hash(request.cookies.get(COOKIE_NAME, ""))))
    if login:
        db.delete(login)
    audit(db, user.id, "logout", "user", user.id)
    response.delete_cookie(COOKIE_NAME, path="/api")
    return {"ok": True}
