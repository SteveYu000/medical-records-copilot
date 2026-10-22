# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

from sqlalchemy import select

from app.core.db import lock_row
from app.core.errors import fail
from app.modules.audit.service import audit
from app.modules.patients.service import require_encounter
from app.modules.rounds.models import Round


def require_round(db, user, round_id, *, write=False, lock=False):
    item = lock_row(db, Round, round_id) if lock else db.get(Round, round_id)
    if item is None:
        fail(404, "查房不存在")
    require_encounter(db, user, item.encounter_id)
    if write and item.owner_id != user.id:
        fail(403, "只能操作本人查房")
    return item


def create_round(db, user, encounter_id, client_key):
    encounter = require_encounter(db, user, encounter_id)
    previous = db.scalar(select(Round).where(Round.owner_id == user.id, Round.client_key == client_key))
    if previous:
        if previous.encounter_id != encounter_id:
            fail(409, "幂等键已用于其他住院记录")
        return previous
    if encounter.discharged_at:
        fail(409, "已出院患者不能新建查房")
    item = Round(encounter_id=encounter_id, owner_id=user.id, client_key=client_key)
    db.add(item)
    db.flush()
    audit(db, user.id, "round_create", "round", item.id)
    return item
