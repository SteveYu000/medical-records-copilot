# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

from fastapi import HTTPException


def fail(code: int, message: str, **details):
    raise HTTPException(code, detail={"message": message, **details})
