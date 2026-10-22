# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.modules.audit.service import audit
from app.modules.identity.models import User
from app.modules.identity.service import current_user
from app.modules.patients.schemas import PatientCreateInput
from app.modules.patients.service import create_local_encounter, encounter_view, list_encounters, require_encounter

router = APIRouter(prefix="/encounters", tags=["patients"])


@router.get("")
def patients(q: str = Query("", max_length=80), limit: int = Query(20, ge=1, le=100),
             offset: int = Query(0, ge=0), user: User = Depends(current_user), db: Session = Depends(get_db, scope="function")):
    audit(db, user.id, "patient_list", "user", user.id, offset=offset)
    return list_encounters(db, user, q, limit, offset)


@router.get("/{encounter_id}")
def detail(encounter_id: str, user: User = Depends(current_user), db: Session = Depends(get_db, scope="function")):
    encounter = require_encounter(db, user, encounter_id)
    audit(db, user.id, "patient_read", "encounter", encounter.id)
    return encounter_view(db, encounter)


@router.post("", status_code=201)
def create(body: PatientCreateInput, user: User = Depends(current_user),
           db: Session = Depends(get_db, scope="function")):
    """新建本地测试患者（生产环境由医院系统同步）。"""
    encounter = create_local_encounter(db, user, body)
    audit(db, user.id, "patient_create", "encounter", encounter["id"], source="local")
    return encounter
