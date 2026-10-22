# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""Add matched_child_texts to reasonableness_guidelines (child chunk highlight).

Revision ID: d4b2e7c9a1f3
Revises: c3f1a9d24b7e
"""
import sqlalchemy as sa
from alembic import op

revision = "d4b2e7c9a1f3"
down_revision = "c3f1a9d24b7e"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("reasonableness_guidelines", sa.Column("matched_child_texts", sa.JSON(), nullable=False, server_default="[]"))


def downgrade():
    op.drop_column("reasonableness_guidelines", "matched_child_texts")
