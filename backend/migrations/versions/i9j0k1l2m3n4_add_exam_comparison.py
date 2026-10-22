# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""Add the neurosurgery exam comparison snapshot to review runs.

Revision ID: i9j0k1l2m3n4
Revises: h8i9j0k1l2m3
"""
import sqlalchemy as sa
from alembic import op

revision = "i9j0k1l2m3n4"
down_revision = "h8i9j0k1l2m3"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("reasonableness_runs", sa.Column("exam_comparison", sa.JSON(), nullable=True))


def downgrade():
    op.drop_column("reasonableness_runs", "exam_comparison")
