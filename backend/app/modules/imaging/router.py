# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

from fastapi import APIRouter, Depends, Query, Request

from app.core.db import get_db
from app.core.errors import fail
from app.modules.identity.models import User
from app.modules.identity.service import current_user
from app.modules.imaging import client, service
from app.modules.imaging.schemas import ImagingAnalysis, ImagingStudyView

router = APIRouter(tags=["imaging"])


@router.get("/encounters/{encounter_id}/imaging", response_model=list[ImagingStudyView])
def list_studies(encounter_id: str, user: User = Depends(current_user), db=Depends(get_db, scope="function")):
    """本次住院历次影像输入。"""
    return service.list_studies(db, user, encounter_id)


@router.post("/encounters/{encounter_id}/imaging", response_model=ImagingAnalysis)
async def analyze(encounter_id: str, request: Request, kind: str = Query("ct"), filename: str = Query("image"),
                  note: str = Query(""), user: User = Depends(current_user), db=Depends(get_db, scope="function")):
    """上传影像（原始二进制 body），调用多模态影像模型（RADAR 等）生成所见/印象。"""
    content = await request.body()
    try:
        return service.analyze(db, user, encounter_id, filename, content, kind, note)
    except client.ImagingUnavailable as exc:
        fail(503, str(exc))
