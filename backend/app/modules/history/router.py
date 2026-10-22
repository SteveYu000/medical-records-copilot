# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.modules.identity.models import User
from app.modules.identity.service import current_user
from app.modules.patients.service import require_encounter
from app.modules.history.service import history_bundle

router = APIRouter(tags=["history"])


@router.get("/encounters/{encounter_id}/history")
def patient_history(encounter_id: str, limit: int = Query(default=3, ge=1, le=10),
                    user: User = Depends(current_user),
                    db: Session = Depends(get_db, scope="function")):
    encounter = require_encounter(db, user, encounter_id)
    return history_bundle(db, encounter, limit=limit)
