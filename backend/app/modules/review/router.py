# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.modules.identity.models import User
from app.modules.identity.service import current_user
from app.modules.review.service import confirm_review, read_review, save_review

router = APIRouter(prefix="/transcripts", tags=["review"])


class SuggestionDecision(BaseModel):
    suggestion_id: str
    status: Literal["accepted", "rejected"]


class SaveInput(BaseModel):
    expected_revision: int = Field(ge=0)
    text: str = Field(max_length=100000)
    decisions: list[SuggestionDecision] = Field(default_factory=list, max_length=1000)


class ConfirmInput(BaseModel):
    revision_id: str
    acknowledged_change_ids: list[str] = Field(max_length=10000)


@router.get("/{transcript_id}/review")
def read(transcript_id: str, user: User = Depends(current_user), db: Session = Depends(get_db, scope="function")):
    return read_review(db, user, transcript_id)


@router.put("/{transcript_id}/review")
def save(transcript_id: str, body: SaveInput, user: User = Depends(current_user), db: Session = Depends(get_db, scope="function")):
    return save_review(db, user, transcript_id, body.expected_revision, body.text, body.decisions)


@router.post("/{transcript_id}/confirm")
def confirm(transcript_id: str, body: ConfirmInput, user: User = Depends(current_user), db: Session = Depends(get_db, scope="function")):
    return confirm_review(db, user, transcript_id, body.revision_id, body.acknowledged_change_ids)
