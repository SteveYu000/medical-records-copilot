# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

from fastapi import APIRouter, Depends, Query

from app.core.db import get_db
from app.modules.identity.models import User
from app.modules.identity.service import current_user
from app.modules.reasonableness import service
from app.modules.reasonableness.schemas import (
    FindingDecisionInput,
    QuestionDecisionInput,
    RecallChainView,
    ReviewRunView,
)

router = APIRouter(tags=["reasonableness"])


@router.get("/documents/{document_id}/reasonableness")
def latest(document_id: str, user: User = Depends(current_user), db=Depends(get_db, scope="function")):
    """最近一次审查结果；尚未审查时返回 null。"""
    return service.latest_for_document(db, user, document_id)


@router.post("/documents/{document_id}/reasonableness", response_model=ReviewRunView)
def run(document_id: str, force: bool = Query(True), user: User = Depends(current_user),
        db=Depends(get_db, scope="function")):
    """立即运行一次审查（默认强制重算）。"""
    return service.run_for_user(db, user, document_id, force=force)


@router.get("/encounters/{encounter_id}/reasonableness")
def for_encounter(encounter_id: str, user: User = Depends(current_user), db=Depends(get_db, scope="function")):
    """本次住院历次审查记录。"""
    return service.list_for_encounter(db, user, encounter_id)


@router.get("/reasonableness/runs/{run_id}/recall", response_model=RecallChainView)
def recall(run_id: str, user: User = Depends(current_user), db=Depends(get_db, scope="function")):
    """某次审查的召回链路：病名 → 查询 → 命中子块 → 父块（图形化数据）。"""
    return service.recall_view(db, user, run_id)


@router.patch("/reasonableness/findings/{finding_id}")
def decide(finding_id: str, body: FindingDecisionInput, user: User = Depends(current_user),
           db=Depends(get_db, scope="function")):
    """医生标注「已知情/不适用」（留痕，不改变病历文本）。"""
    return service.decide_finding(db, user, finding_id, body.review_status)


@router.patch("/reasonableness/runs/{run_id}/questions/{target}")
def decide_question(run_id: str, target: str, body: QuestionDecisionInput,
                    user: User = Depends(current_user), db=Depends(get_db, scope="function")):
    """记录核对问题的“暂不处理/补充”状态（不改变病历文本）。"""
    return service.decide_question(db, user, run_id, target, body.status, body.note)
