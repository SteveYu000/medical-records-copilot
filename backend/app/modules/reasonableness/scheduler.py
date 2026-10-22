# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""周期性调度：对到期的未确认病历运行合理性审查。

由本地 worker（app.cli worker）按 `REVIEW_INTERVAL_SECONDS` 触发；
每个文书按其科室间隔 gate，已审查的当前版本自动跳过（幂等）。
"""

from __future__ import annotations

import logging
import time

from app.core import db as db_module
from app.core.config import get_settings
from app.modules.documents.models import ClinicalDocument
from app.modules.reasonableness.service import due_targets, execute_review

logger = logging.getLogger(__name__)

_last_run = 0.0


def tick(now: float | None = None, *, force: bool = False) -> int:
    """若距上次触发已达到全局间隔，则扫描并审查到期文书，返回本轮审查数。"""
    global _last_run
    settings = get_settings()
    if not settings.reasonableness_enabled:
        return 0
    now = now or time.time()
    if not force and now - _last_run < settings.review_interval_seconds:
        return 0
    _last_run = now
    factory = db_module.session_factory()
    with factory() as db:
        targets = due_targets(db, now)
    reviewed = 0
    for document_id in targets:
        try:
            with factory.begin() as db:
                document = db.get(ClinicalDocument, document_id)
                if document is None:
                    continue
                execute_review(db, document, None, force=True)
                reviewed += 1
        except Exception:  # noqa: BLE001 - 周期任务不应因单份病历失败而中断
            logger.exception("合理性审查失败：document=%s", document_id)
    if reviewed:
        logger.info("合理性审查完成 %d 份", reviewed)
    return reviewed
