# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

from sqlalchemy import select

from app.core.config import get_settings
from app.core.errors import fail
from app.modules.audit.service import audit
from app.modules.imaging import client
from app.modules.imaging.models import ImagingStudy
from app.modules.patients.service import require_encounter


def compose_text(study: ImagingStudy) -> str:
    parts = []
    if study.findings:
        parts.append(f"影像所见：{study.findings}")
    if study.impression:
        parts.append(f"影像印象：{study.impression}")
    return "\n".join(parts)


def view(study: ImagingStudy) -> dict:
    return {column.name: getattr(study, column.name) for column in study.__table__.columns}


def analyze(db, user, encounter_id: str, filename: str, content: bytes, kind: str = "ct", note: str = "") -> dict:
    require_encounter(db, user, encounter_id)
    settings = get_settings()
    if not content:
        fail(422, "影像文件为空")
    if len(content) > settings.radar_max_bytes:
        fail(422, "影像文件过大")
    result = client.analyze(filename, content, kind, note)  # 未配置/不可用时抛 ImagingUnavailable
    study = ImagingStudy(encounter_id=encounter_id, actor_id=user.id, kind=kind, filename=filename,
                         model_id=result["model"], findings=result["findings"], impression=result["impression"],
                         degraded=not (result["findings"] or result["impression"]))
    db.add(study)
    db.flush()
    audit(db, user.id, "imaging_analyzed", "imaging_study", study.id, kind=kind, model=result["model"])
    return {"study": view(study), "text": compose_text(study)}


def list_studies(db, user, encounter_id: str) -> list[dict]:
    require_encounter(db, user, encounter_id)
    studies = db.scalars(select(ImagingStudy).where(ImagingStudy.encounter_id == encounter_id)
                         .order_by(ImagingStudy.created_at.desc()).limit(50)).all()
    return [view(item) for item in studies]
