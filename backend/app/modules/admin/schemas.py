# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

Role = Literal["doctor", "admin"]


class UserCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    username: str = Field(min_length=1, max_length=80)
    name: str = Field(min_length=1, max_length=80)
    department: str = Field(min_length=1, max_length=80)
    role: Role = "doctor"
    password: str = Field(min_length=12, max_length=200)

    @model_validator(mode="after")
    def clean(self):
        for field in ("username", "name", "department"):
            value = getattr(self, field).strip()
            if not value:
                raise ValueError(f"{field} 不能为空")
            if field == "username" and any(char.isspace() for char in value):
                raise ValueError("账号不能包含空白字符")
            setattr(self, field, value)
        return self


class UserUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str | None = Field(default=None, min_length=1, max_length=80)
    department: str | None = Field(default=None, min_length=1, max_length=80)
    role: Role | None = None
    active: bool | None = None

    @model_validator(mode="after")
    def clean(self):
        for field in ("name", "department"):
            value = getattr(self, field)
            if value is not None:
                value = value.strip()
                if not value:
                    raise ValueError(f"{field} 不能为空")
                setattr(self, field, value)
        return self


class PasswordReset(BaseModel):
    model_config = ConfigDict(extra="forbid")
    password: str = Field(min_length=12, max_length=200)
