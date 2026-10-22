# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

import hashlib
import os
import tempfile
from pathlib import Path
from typing import Protocol

from app.core.config import get_settings


class AudioStorage(Protocol):
    def write(self, key: str, data: bytes) -> None: ...
    def path(self, key: str) -> Path: ...


class SharedFileStorage:
    """Every API/worker replica must mount the same private storage root."""

    def __init__(self, root: Path):
        self.root = root.resolve()

    def path(self, key: str) -> Path:
        candidate = (self.root / key).resolve()
        if not candidate.is_relative_to(self.root) or candidate == self.root:
            raise ValueError("Invalid storage key")
        return candidate

    def write(self, key: str, data: bytes) -> None:
        target = self.path(key)
        target.parent.mkdir(parents=True, exist_ok=True)
        fd, temporary = tempfile.mkstemp(prefix=".upload-", dir=target.parent)
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(data)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, target)
        finally:
            Path(temporary).unlink(missing_ok=True)


def storage() -> AudioStorage:
    return SharedFileStorage(get_settings().storage_root)


def sha256_file(path: Path):
    checksum = hashlib.sha256()
    with path.open("rb") as handle:
        for data in iter(lambda: handle.read(1024 * 1024), b""):
            checksum.update(data)
    return checksum.hexdigest()
