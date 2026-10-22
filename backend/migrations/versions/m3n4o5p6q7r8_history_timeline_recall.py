# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""Persist the patient history timeline and history-scoped recall.

Revision ID: m3n4o5p6q7r8
Revises: l2m3n4o5p6q7
"""

import sqlalchemy as sa
from alembic import op

revision = "m3n4o5p6q7r8"
down_revision = "l2m3n4o5p6q7"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("reasonableness_runs") as batch:
        batch.add_column(sa.Column("history_timeline", sa.JSON(), nullable=True))
        batch.add_column(sa.Column("history_evidence", sa.JSON(), nullable=True))
    with op.batch_alter_table("reasonableness_recall_queries") as batch:
        batch.add_column(sa.Column("scope", sa.String(12), nullable=False, server_default="current"))


def downgrade():
    with op.batch_alter_table("reasonableness_recall_queries") as batch:
        batch.drop_column("scope")
    with op.batch_alter_table("reasonableness_runs") as batch:
        batch.drop_column("history_evidence")
        batch.drop_column("history_timeline")
