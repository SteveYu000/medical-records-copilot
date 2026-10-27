# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

from app.cli import seed_demo
from app.modules.identity.models import User
from sqlalchemy import select, text


def test_seed_demo_preserves_dataset_database(environment):
    with environment.begin() as db:
        db.execute(text("CREATE TABLE dataset_cases (case_id TEXT PRIMARY KEY)"))
        doctor = db.scalar(select(User).where(User.username == "doctor"))
        doctor.department = "数据集测试科室"
    seed_demo()
    with environment() as db:
        doctor = db.scalar(select(User).where(User.username == "doctor"))
        assert doctor.department == "数据集测试科室"
