# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""Add local completion memory for accepted continuations.

Revision ID: f6a7b8c9d0e1
Revises: e5c3f1a8b902
"""
import sqlalchemy as sa
from alembic import op

revision = "f6a7b8c9d0e1"
down_revision = "e5c3f1a8b902"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "completion_memory",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("actor_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("department", sa.String(80), nullable=False, server_default=""),
        sa.Column("section", sa.String(24), nullable=False),
        sa.Column("patient_scope", sa.String(36), nullable=False),
        sa.Column("context_key", sa.String(120), nullable=False),
        sa.Column("text", sa.String(200), nullable=False),
        sa.Column("replace_tail", sa.String(32), nullable=False, server_default=""),
        sa.Column("accept_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("reject_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_used_at", sa.Float(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.Float(), nullable=False, server_default="0"),
        sa.UniqueConstraint("actor_id", "department", "section", "patient_scope",
                            "context_key", "text", "replace_tail",
                            name="uq_completion_memory_entry"),
    )
    op.create_index("ix_completion_memory_actor_id", "completion_memory", ["actor_id"])


def downgrade():
    op.drop_index("ix_completion_memory_actor_id", table_name="completion_memory")
    op.drop_table("completion_memory")
