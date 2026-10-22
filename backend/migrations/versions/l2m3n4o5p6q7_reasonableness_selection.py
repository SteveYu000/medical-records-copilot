# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""Persist the optional semantic selection metadata per review run.

Revision ID: l2m3n4o5p6q7
Revises: k1l2m3n4o5p6
"""

import sqlalchemy as sa
from alembic import op

revision = "l2m3n4o5p6q7"
down_revision = "k1l2m3n4o5p6"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("reasonableness_runs") as batch:
        batch.add_column(sa.Column("selection", sa.JSON(), nullable=True))


def downgrade():
    with op.batch_alter_table("reasonableness_runs") as batch:
        batch.drop_column("selection")
