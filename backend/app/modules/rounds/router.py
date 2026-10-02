from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select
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


@router.post("/rounds", status_code=201)
def create(body: RoundInput, user: User = Depends(current_user), db: Session = Depends(get_db, scope="function")):
    return create_round(db, user, body.encounter_id, body.client_key)


@router.get("/encounters/{encounter_id}/rounds")
def history(encounter_id: str, user: User = Depends(current_user), db: Session = Depends(get_db, scope="function")):
    require_encounter(db, user, encounter_id)
    return list(db.scalars(select(Round).where(Round.encounter_id == encounter_id)
                           .order_by(Round.created_at.desc()).limit(100)))


@router.post("/rounds/{round_id}/complete")
def complete(round_id: str, user: User = Depends(current_user), db: Session = Depends(get_db, scope="function")):
    from app.modules.recordings.service import round_has_unfinished_audio
    item = require_round(db, user, round_id, write=True, lock=True)
    if round_has_unfinished_audio(db, item.id):
        fail(409, "请先完成所有录音段上传，或放弃中断录音")
    item.status = "completed"
    audit(db, user.id, "round_complete", "round", item.id)
    return item
