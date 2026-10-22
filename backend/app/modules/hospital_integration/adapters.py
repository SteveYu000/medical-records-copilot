# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class HospitalEncounter:
    patient_external_id: str
    encounter_external_id: str
    hospital_no: str
    name: str
    sex: str
    birth_date: str
    department: str
    ward: str
    bed: str
    admitted_at: str
    doctor_usernames: tuple[str, ...]
    discharged_at: str | None = None


class HospitalAdapter(Protocol):
    def fetch_encounters(self, cursor: str | None) -> tuple[list[HospitalEncounter], str]: ...


class DemoHospitalAdapter:
    def fetch_encounters(self, cursor=None):
        return [HospitalEncounter(f"demo-p-{i}", f"demo-e-{i}", f"TEST-{i:04d}",
                                 f"测试患者{i}", "男" if i % 2 else "女", "1970-01-01",
                                 "神经外科" if i <= 3 else "外科", "测试病区", f"{i:02d}",
                                 "2026-10-01T08:00:00+08:00",
                                 ("doctor",) if i <= 3 else ("other",))
                for i in range(1, 6)], "demo-neurosurgery-v2"
