# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

from fastapi import APIRouter, Depends, Query

from app.core.db import get_db
from app.modules.identity.service import admin_user, current_user
from app.modules.knowledge import service
from app.modules.knowledge.schemas import GuidelineSearch, guideline_search

router = APIRouter(tags=["knowledge"])


@router.get("/knowledge/health")
def health(user=Depends(current_user)):
    return service.health()


@router.get("/knowledge/search", response_model=GuidelineSearch)
def search(q: str = Query(min_length=1, max_length=500), topk: int = Query(5, ge=1, le=50),
           doc: str | None = Query(default=None, max_length=80), user=Depends(current_user)):
    return guideline_search(service.search(q, topk, doc), q)


@router.get("/encounters/{encounter_id}/guidelines", response_model=GuidelineSearch)
def encounter_guidelines(encounter_id: str, topk: int = Query(5, ge=1, le=50),
                         user=Depends(current_user), db=Depends(get_db, scope="function")):
    data = service.guidelines_for_encounter(db, user, encounter_id, topk)
    return guideline_search(data, data.get("query", ""))


@router.post("/knowledge/cache/clear")
def clear_cache(user=Depends(admin_user)):
    """清空指南检索缓存（上传新指南或重建索引后由管理员调用）。"""
    return {"cleared": service.clear_cache()}
