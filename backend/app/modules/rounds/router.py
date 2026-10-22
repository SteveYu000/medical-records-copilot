# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

import time
from datetime import datetime

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.errors import fail
from app.modules.audit.service import audit
from app.modules.identity.models import User
from app.modules.identity.service import current_user
from app.modules.patients.service import require_encounter
from app.modules.rounds.models import Round
from app.modules.rounds.service import create_round, require_round

router = APIRouter(tags=["rounds"])


class RoundInput(BaseModel):
    encounter_id: str
    client_key: str = Field(min_length=1, max_length=80)


class RoundTextInput(BaseModel):
    expected_revision: int = Field(ge=0)
    text: str = Field(max_length=15000)
    occurred_at: datetime


@router.post("/rounds", status_code=201)
def create(body: RoundInput, user: User = Depends(current_user), db: Session = Depends(get_db, scope="function")):
    return create_round(db, user, body.encounter_id, body.client_key)


@router.get("/encounters/{encounter_id}/rounds")
def history(encounter_id: str, user: User = Depends(current_user), db: Session = Depends(get_db, scope="function")):
    require_encounter(db, user, encounter_id)
    return list(db.scalars(select(Round).where(Round.encounter_id == encounter_id)
                           .order_by(Round.created_at.desc()).limit(100)))


@router.get("/rounds/{round_id}")
def read(round_id: str, user: User = Depends(current_user), db: Session = Depends(get_db, scope="function")):
    item = require_round(db, user, round_id)
    audit(db, user.id, "round_read", "round", item.id)
    return item


@router.put("/rounds/{round_id}/input")
def save_input(round_id: str, body: RoundTextInput, user: User = Depends(current_user),
               db: Session = Depends(get_db, scope="function")):
    item = require_round(db, user, round_id, write=True, lock=True)
    if item.status != "open":
        fail(409, "已结束查房不能修改输入，请新建查房")
    if body.occurred_at.tzinfo is None:
        fail(422, "查房时间必须包含时区")
    if item.input_revision != body.expected_revision:
        fail(409, "查房输入已被修改，请刷新后合并", current_revision=item.input_revision)
    if item.input_text == body.text and item.occurred_at == body.occurred_at.timestamp():
        return item
    changed = db.execute(update(Round).where(Round.id == item.id, Round.input_revision == body.expected_revision)
        .values(input_text=body.text, occurred_at=body.occurred_at.timestamp(),
                input_revision=body.expected_revision + 1, updated_at=time.time()))
    if changed.rowcount != 1:
        fail(409, "查房输入保存冲突，请刷新后合并")
    db.refresh(item)
    audit(db, user.id, "round_input_save", "round", item.id, revision=item.input_revision)
    return item


@router.post("/rounds/{round_id}/complete")
def complete(round_id: str, user: User = Depends(current_user), db: Session = Depends(get_db, scope="function")):
    from app.modules.recordings.service import round_has_unfinished_audio
    item = require_round(db, user, round_id, write=True, lock=True)
    if round_has_unfinished_audio(db, item.id):
        fail(409, "请先完成所有录音段上传，或放弃中断录音")
    item.status = "completed"
    audit(db, user.id, "round_complete", "round", item.id)
    return item
