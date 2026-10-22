# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""Persist the guideline recall chain per review run.

Revision ID: k1l2m3n4o5p6
Revises: j0k1l2m3n4o5
"""

import sqlalchemy as sa
from alembic import op

revision = "k1l2m3n4o5p6"
down_revision = "j0k1l2m3n4o5"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "reasonableness_recall_queries",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("run_id", sa.String(36), sa.ForeignKey("reasonableness_runs.id"), nullable=False),
        sa.Column("term", sa.String(80), nullable=False),
        sa.Column("query", sa.String(120), nullable=False),
        sa.Column("query_kind", sa.String(16), nullable=False, server_default="standard"),
        sa.Column("query_index", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("hit_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("error", sa.String(200), nullable=True),
        sa.Column("hits", sa.JSON(), nullable=False, server_default="[]"),
    )
    op.create_index("ix_reasonableness_recall_queries_run_id",
                    "reasonableness_recall_queries", ["run_id"])
    op.create_index("ix_reasonableness_recall_queries_term",
                    "reasonableness_recall_queries", ["term"])


def downgrade():
    op.drop_index("ix_reasonableness_recall_queries_term",
                  table_name="reasonableness_recall_queries")
    op.drop_index("ix_reasonableness_recall_queries_run_id",
                  table_name="reasonableness_recall_queries")
    op.drop_table("reasonableness_recall_queries")
