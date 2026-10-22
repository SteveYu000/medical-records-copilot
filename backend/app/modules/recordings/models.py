# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

import time

from sqlalchemy import Float, ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, new_id


class Recording(Base):
    __tablename__ = "recordings"
    __table_args__ = (UniqueConstraint("owner_id", "client_key"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    round_id: Mapped[str] = mapped_column(ForeignKey("rounds.id"), index=True)
    encounter_id: Mapped[str] = mapped_column(ForeignKey("encounters.id"), index=True)
    owner_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    client_key: Mapped[str] = mapped_column(String(80))
    active_key: Mapped[str | None] = mapped_column(String(36), unique=True)
    capture_state: Mapped[str] = mapped_column(String(20), default="recording")
    upload_state: Mapped[str] = mapped_column(String(20), default="receiving")
    audio_state: Mapped[str] = mapped_column(String(20), default="pending")
    heartbeat_at: Mapped[float] = mapped_column(Float, default=time.time)
    created_at: Mapped[float] = mapped_column(Float, default=time.time)
    stopped_at: Mapped[float | None] = mapped_column(Float)
    duration_ms: Mapped[int | None] = mapped_column()
    expected_chunks: Mapped[int | None] = mapped_column()
    codec: Mapped[str] = mapped_column(String(20), default="opus")
    bitrate: Mapped[int] = mapped_column(default=64000)
    application: Mapped[str] = mapped_column(String(20), default="voip")
    channels: Mapped[int] = mapped_column(default=1)
    format: Mapped[str] = mapped_column(String(20), default="ogg")
