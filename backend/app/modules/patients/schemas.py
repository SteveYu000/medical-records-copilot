# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

from pydantic import BaseModel, Field


class PatientCreateInput(BaseModel):
    """本地测试患者；生产环境由医院同步服务写入。"""

    name: str = Field(min_length=1, max_length=80)
    sex: str = Field(default="未知", max_length=10)
    birth_date: str = Field(default="", max_length=10)
    hospital_no: str = Field(default="", max_length=80)
    department: str = Field(default="", max_length=80)
    ward: str = Field(default="", max_length=80)
    bed: str = Field(default="", max_length=20)
    admitted_at: str = Field(default="", max_length=32)
