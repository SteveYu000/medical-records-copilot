# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

from sqlalchemy import select

from app.modules.audit.service import audit
from app.modules.identity.models import User
from app.modules.patients.service import upsert_hospital_encounter


def sync_encounters(db, adapter, cursor=None):
    records, next_cursor = adapter.fetch_encounters(cursor)
    for record in records:
        user_ids = list(db.scalars(select(User.id).where(User.username.in_(record.doctor_usernames))))
        encounter = upsert_hospital_encounter(db, record, user_ids)
        audit(db, None, "hospital_sync", "encounter", encounter.id)
    return next_cursor
