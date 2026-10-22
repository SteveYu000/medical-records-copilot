# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""Add imaging_studies (DAMO RADAR multimodal imaging input).

Revision ID: e5c3f1a8b902
Revises: d4b2e7c9a1f3
"""
import sqlalchemy as sa
from alembic import op

revision = "e5c3f1a8b902"
down_revision = "d4b2e7c9a1f3"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("imaging_studies",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("encounter_id", sa.String(36), sa.ForeignKey("encounters.id"), nullable=False),
        sa.Column("actor_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False, server_default="ct"),
        sa.Column("filename", sa.String(200), nullable=False, server_default=""),
        sa.Column("model_id", sa.String(80), nullable=True),
        sa.Column("findings", sa.Text(), nullable=False, server_default=""),
        sa.Column("impression", sa.Text(), nullable=False, server_default=""),
        sa.Column("degraded", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.Float(), nullable=False))
    op.create_index("ix_imaging_studies_encounter_id", "imaging_studies", ["encounter_id"])


def downgrade():
    op.drop_table("imaging_studies")
