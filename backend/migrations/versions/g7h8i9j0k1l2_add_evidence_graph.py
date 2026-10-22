# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""Add the evidence-chain graph to review runs.

Revision ID: g7h8i9j0k1l2
Revises: f6a7b8c9d0e1
"""
import sqlalchemy as sa
from alembic import op

revision = "g7h8i9j0k1l2"
down_revision = "f6a7b8c9d0e1"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("reasonableness_runs", sa.Column("evidence_graph", sa.JSON(), nullable=True))


def downgrade():
    op.drop_column("reasonableness_runs", "evidence_graph")
