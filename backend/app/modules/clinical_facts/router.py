# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.errors import fail
from app.modules.audit.service import audit
from app.modules.clinical_facts.models import FactSnapshot
from app.modules.clinical_facts.schemas import (
    FactDecisionInput,
    ManualFactInput,
    SnapshotInput,
)
from app.modules.clinical_facts.service import (
    create_manual,
    decide_fact,
    list_facts,
    publish_snapshot,
    snapshot_view,
    update_pending,
)
from app.modules.identity.models import User
from app.modules.identity.service import current_user
from app.modules.patients.service import require_encounter

router = APIRouter(tags=["clinical-facts"])


@router.get("/encounters/{encounter_id}/facts")
def facts(encounter_id: str, user: User = Depends(current_user), db: Session = Depends(get_db, scope="function")):
    result = list_facts(db, user, encounter_id)
    audit(db, user.id, "fact_list", "encounter", encounter_id)
    return result


@router.get("/fact-snapshots/{snapshot_id}")
def read_snapshot(snapshot_id: str, user: User = Depends(current_user), db: Session = Depends(get_db, scope="function")):
    item = db.get(FactSnapshot, snapshot_id)
    if not item:
        fail(404, "事实快照不存在")
    require_encounter(db, user, item.encounter_id)
    audit(db, user.id, "fact_snapshot_read", "fact_snapshot", item.id)
    return snapshot_view(item)


@router.post("/encounters/{encounter_id}/facts", status_code=201)
def manual(encounter_id: str, body: ManualFactInput, user: User = Depends(current_user),
           db: Session = Depends(get_db, scope="function")):
    return create_manual(db, user, encounter_id, body)


@router.put("/facts/{fact_id}")
def edit(fact_id: str, body: ManualFactInput, user: User = Depends(current_user),
         db: Session = Depends(get_db, scope="function")):
    return update_pending(db, user, fact_id, body)


@router.post("/facts/{fact_id}/decision")
def decision(fact_id: str, body: FactDecisionInput, user: User = Depends(current_user),
             db: Session = Depends(get_db, scope="function")):
    return decide_fact(db, user, fact_id, body.status)


@router.post("/fact-snapshots", status_code=201)
def snapshot(body: SnapshotInput, user: User = Depends(current_user), db: Session = Depends(get_db, scope="function")):
    return publish_snapshot(db, user, body)
