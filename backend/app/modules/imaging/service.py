# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

import hashlib

import time



from sqlalchemy import select



from app.core.config import get_settings

from app.core.errors import fail

from app.modules.audit.service import audit

from app.modules.clinical_facts.models import ClinicalFact

from app.modules.clinical_facts.service import fact_view

from app.modules.imaging import client, image

from app.modules.imaging.errors import ImagingRejected

from app.modules.imaging.models import ImagingStudy

from app.modules.patients.service import require_encounter



KINDS = {"ct", "mri", "xray", "other"}

MAX_NOTE = 500

MAX_FILENAME = 200





def compose_text(study: ImagingStudy) -> str:

    parts = []

    findings = (study.findings or "").strip()

    impression = (study.impression or "").strip()

    if findings:

        parts.append(findings if findings.startswith("影像所见") else f"影像所见：{findings}")

    if impression:

        parts.append(impression if impression.startswith(("影像印象", "影像诊断")) else f"影像印象：{impression}")

    return "\n".join(parts)





def view(study: ImagingStudy) -> dict:

    return {column.name: getattr(study, column.name) for column in study.__table__.columns}





def _public(item: ImagingStudy) -> dict:

    """Evidence snapshot: no filename, raw output, or image bytes in the review graph."""

    return {"id": item.id, "kind": item.kind, "model_id": item.model_id,

            "prompt_version": item.prompt_version, "sha256": item.sha256,

            "findings": item.findings, "impression": item.impression,

            "quality": item.quality, "status": item.status, "degraded": item.degraded,

            "created_at": item.created_at, "reviewed_at": item.reviewed_at}





def _validate(kind: str, filename: str, note: str) -> None:

    if kind not in KINDS:

        fail(422, "检查类型必须是 ct、mri、xray 或 other")

    if not filename or len(filename) > MAX_FILENAME:

        fail(422, "影像文件名无效或过长")

    if len(note) > MAX_NOTE:

        fail(422, f"临床补充不能超过 {MAX_NOTE} 字")





def _get_study(db, user, study_id: str) -> ImagingStudy:

    study = db.get(ImagingStudy, study_id)

    if not study:

        fail(404, "影像记录不存在")

    require_encounter(db, user, study.encounter_id)

    return study





async def analyze(db, user, encounter_id: str, filename: str, content: bytes,

                  kind: str = "ct", note: str = "", document_id: str | None = None) -> dict:

    require_encounter(db, user, encounter_id)

    _validate(kind, filename, note)

    settings = get_settings()

    if not content:

        fail(422, "影像文件为空")

    if len(content) > settings.radar_max_bytes:

        fail(413, "影像文件过大")



    digest = hashlib.sha256(content).hexdigest()

    existing = db.scalar(select(ImagingStudy).where(

        ImagingStudy.encounter_id == encounter_id,

        ImagingStudy.sha256 == digest,

        ImagingStudy.kind == kind,

        ImagingStudy.note == note,

        ImagingStudy.status != "rejected",

    ).order_by(ImagingStudy.created_at.desc()).limit(1))

    if existing and not existing.degraded:

        audit(db, user.id, "imaging_reused", "imaging_study", existing.id, kind=kind,

              model=existing.model_id, sha256=digest)

        return {"study": view(existing), "text": compose_text(existing), "reused": True}



    try:

        prepared = image.prepare(content, filename, max_bytes=settings.radar_max_bytes,

                                 max_dimension=settings.radar_max_image_dimension,

                                 jpeg_quality=settings.radar_jpeg_quality)

    except ImagingRejected as exc:

        fail(422, str(exc))



    result = await client.analyze(prepared, kind, note)

    study = ImagingStudy(

        encounter_id=encounter_id, document_id=document_id, actor_id=user.id, kind=kind,

        filename=filename[:MAX_FILENAME], note=note, model_id=result["model"],

        prompt_version=result["prompt_version"], request_id=result.get("request_id", ""),

        sha256=digest, mime=prepared.mime, width=prepared.width, height=prepared.height,

        original_width=prepared.original_width, original_height=prepared.original_height,

        bytes=prepared.original_bytes, findings=result["findings"], impression=result["impression"],

        raw_output=result.get("raw_output", ""), quality=result.get("quality", ""),

        status="draft", degraded=bool(result.get("degraded")),

        latency_ms=int(result.get("latency_ms") or 0),

    )

    db.add(study)

    db.flush()

    audit(db, user.id, "imaging_analyzed", "imaging_study", study.id, kind=kind,

          model=result["model"], sha256=digest, bytes=prepared.original_bytes,

          width=prepared.width, height=prepared.height, latency_ms=study.latency_ms,

          degraded=study.degraded)

    return {"study": view(study), "text": compose_text(study), "reused": False}





def list_studies(db, user, encounter_id: str) -> list[dict]:

    require_encounter(db, user, encounter_id)

    studies = db.scalars(select(ImagingStudy).where(ImagingStudy.encounter_id == encounter_id)

                         .order_by(ImagingStudy.created_at.desc()).limit(50)).all()

    return [view(item) for item in studies]





def get_study(db, user, study_id: str) -> dict:

    return view(_get_study(db, user, study_id))





def confirm(db, user, study_id: str, status: str = "confirmed") -> dict:

    if status not in {"confirmed", "rejected"}:

        fail(422, "影像状态必须是 confirmed 或 rejected")

    study = _get_study(db, user, study_id)

    if study.status == "rejected" and status == "confirmed":

        fail(409, "已拒绝的影像不能直接确认，请重新分析")

    if status == "rejected":

        for fact in db.scalars(select(ClinicalFact).where(

                ClinicalFact.encounter_id == study.encounter_id).limit(500)).all():

            if (fact.source or {}).get("study_id") == study.id:

                fail(409, "该影像已导入临床事实，请先处理对应事实再拒绝影像")

    study.status = status

    study.reviewer_id = user.id

    study.reviewed_at = time.time()

    audit(db, user.id, "imaging_confirmed" if status == "confirmed" else "imaging_rejected",

          "imaging_study", study.id, kind=study.kind, model=study.model_id)

    db.flush()

    return view(study)





def import_fact(db, user, study_id: str) -> dict:

    study = _get_study(db, user, study_id)

    if study.status != "confirmed":

        fail(409, "请先由医生确认影像结论，再导入为临床事实")

    for item in db.scalars(select(ClinicalFact).where(

            ClinicalFact.encounter_id == study.encounter_id).limit(500)).all():

        source = item.source or {}

        if source.get("study_id") == study.id:

            return fact_view(item)

    statement = compose_text(study).strip()[:2000]

    if not statement:

        fail(422, "影像结论为空，不能导入事实")

    fact = ClinicalFact(

        encounter_id=study.encounter_id, statement=statement, section="objective",

        concept=f"{study.kind.upper()}影像", subject="patient", temporal="current",

        polarity="unknown", certainty="certain", event_state="result",

        source={"kind": "imaging_study", "study_id": study.id, "sha256": study.sha256,

                "model_id": study.model_id, "prompt_version": study.prompt_version,

                "quote": (study.impression or study.findings)[:500]},

        status="pending", author_id=user.id,

    )

    db.add(fact)

    db.flush()

    audit(db, user.id, "imaging_fact_imported", "fact", fact.id, study_id=study.id)

    return fact_view(fact)





def review_bundle(db, encounter_id: str, limit: int = 5) -> list[dict]:

    """Confirmed imaging evidence for the reasonableness run; never drafts."""

    studies = db.scalars(select(ImagingStudy).where(

        ImagingStudy.encounter_id == encounter_id,

        ImagingStudy.status == "confirmed",

    ).order_by(ImagingStudy.created_at.desc()).limit(limit)).all()

    return [_public(item) for item in studies]

