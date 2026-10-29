# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

from typing import Literal



from fastapi import APIRouter, Depends, Query, Request



from app.core.config import get_settings

from app.core.db import get_db

from app.core.errors import fail

from app.modules.documents.service import require_document

from app.modules.identity.models import User

from app.modules.identity.service import current_user

from app.modules.imaging import client, service

from app.modules.imaging.schemas import ImagingAnalysis, ImagingDecision, ImagingStudyView



router = APIRouter(tags=["imaging"])





async def _read_limited_body(request: Request, limit: int) -> bytes:

    declared = request.headers.get("content-length")

    if declared:

        try:

            if int(declared) > limit:

                fail(413, "影像文件过大")

        except ValueError:

            fail(400, "Content-Length 无效")

    body = bytearray()

    async for chunk in request.stream():

        body.extend(chunk)

        if len(body) > limit:

            fail(413, "影像文件过大")

    return bytes(body)





@router.get("/encounters/{encounter_id}/imaging", response_model=list[ImagingStudyView])

def list_studies(encounter_id: str, user: User = Depends(current_user), db=Depends(get_db, scope="function")):

    """本次住院历次影像输入（含草稿、已确认、已拒绝）。"""

    return service.list_studies(db, user, encounter_id)





@router.get("/imaging/{study_id}", response_model=ImagingStudyView)

def get_study(study_id: str, user: User = Depends(current_user), db=Depends(get_db, scope="function")):

    return service.get_study(db, user, study_id)





@router.post("/encounters/{encounter_id}/imaging", response_model=ImagingAnalysis)

async def analyze(encounter_id: str, request: Request,

                  kind: Literal["ct", "mri", "xray", "other"] = Query("ct"),

                  filename: str = Query("image", min_length=1, max_length=200),

                  note: str = Query("", max_length=500),

                  document_id: str | None = Query(None, max_length=36),

                  user: User = Depends(current_user), db=Depends(get_db, scope="function")):

    """上传影像（原始二进制 body），调用多模态影像模型生成结构化所见/印象。"""

    if document_id:

        document = require_document(db, user, document_id)

        if document.encounter_id != encounter_id:

            fail(422, "病历文书不属于本次住院")

    content = await _read_limited_body(request, get_settings().radar_max_bytes)

    try:

        return await service.analyze(db, user, encounter_id, filename, content, kind, note, document_id)

    except client.ImagingRejected as exc:

        fail(422, str(exc))

    except client.ImagingInvalid as exc:

        fail(502, str(exc))

    except client.ImagingUnavailable as exc:

        fail(503, str(exc))





@router.post("/imaging/{study_id}/decision", response_model=ImagingStudyView)

def decide(study_id: str, body: ImagingDecision, user: User = Depends(current_user),

           db=Depends(get_db, scope="function")):

    """医生确认或拒绝模型结论；只有 confirmed 会进入审查证据链。"""

    return service.confirm(db, user, study_id, body.status)





@router.post("/imaging/{study_id}/import-fact")

def import_fact(study_id: str, user: User = Depends(current_user), db=Depends(get_db, scope="function")):

    """把已确认的影像结论导入为待核对 ClinicalFact（不自动改写病历）。"""

    return service.import_fact(db, user, study_id)

