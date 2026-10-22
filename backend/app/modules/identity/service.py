# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

import hashlib
import secrets
import time

from fastapi import Depends, Request
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.db import get_db
from app.core.errors import fail
from app.modules.identity.models import LoginSession, User

COOKIE_NAME = "mrc_session"


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    result = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 600_000)
    return f"pbkdf2_sha256$600000${salt.hex()}${result.hex()}"


def verify_password(password: str, encoded: str) -> bool:
    _, rounds, salt, expected = encoded.split("$")
    actual = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), int(rounds))
    return secrets.compare_digest(actual.hex(), expected)


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def user_view(user: User):
    return {"id": user.id, "username": user.username, "name": user.name,
            "department": user.department, "role": user.role}


def current_user(request: Request, db: Session = Depends(get_db, scope="function")) -> User:
    now = time.time()
    token = request.cookies.get(COOKIE_NAME, "")
    login = db.scalar(select(LoginSession).where(LoginSession.token_hash == token_hash(token)))
    if login is None or min(login.expires_at, login.idle_until) <= now:
        fail(401, "登录已过期，请重新登录")
    user = db.get(User, login.user_id)
    if user is None or not user.active:
        fail(401, "账号不可用")
    if login.touched_at < now - 60:
        db.execute(update(LoginSession).where(LoginSession.id == login.id).values(
            touched_at=now, idle_until=now + get_settings().session_idle_seconds))
    return user


def admin_user(user: User = Depends(current_user)):
    if user.role != "admin":
        fail(403, "需要管理员权限")
    return user
