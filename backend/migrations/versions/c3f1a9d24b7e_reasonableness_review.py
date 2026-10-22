# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""Add reasonableness review tables (S1-S6 medical record review).

Revision ID: c3f1a9d24b7e
Revises: b926dcbe4721
"""
import sqlalchemy as sa
from alembic import op

revision = "c3f1a9d24b7e"
down_revision = "b926dcbe4721"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("reasonableness_runs",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("encounter_id", sa.String(36), sa.ForeignKey("encounters.id"), nullable=False),
        sa.Column("document_id", sa.String(36), sa.ForeignKey("clinical_documents.id"), nullable=False),
        sa.Column("state_version", sa.Integer(), nullable=False),
        sa.Column("total_score", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("grade", sa.String(8), nullable=False, server_default="存疑"),
        sa.Column("factor_scores", sa.JSON(), nullable=False),
        sa.Column("degraded", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("degrade_reason", sa.String(80), nullable=True),
        sa.Column("model_id", sa.String(80), nullable=True),
        sa.Column("scored_at", sa.Float(), nullable=False),
        sa.UniqueConstraint("document_id", "state_version"))
    op.create_index("ix_reasonableness_runs_encounter_id", "reasonableness_runs", ["encounter_id"])
    op.create_index("ix_reasonableness_runs_document_id", "reasonableness_runs", ["document_id"])

    op.create_table("reasonableness_terms",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("run_id", sa.String(36), sa.ForeignKey("reasonableness_runs.id"), nullable=False),
        sa.Column("std_term", sa.String(80), nullable=False),
        sa.Column("raw_text", sa.String(200), nullable=False),
        sa.Column("category", sa.String(24), nullable=False),
        sa.Column("negated", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("certainty", sa.String(16), nullable=False, server_default="unknown"),
        sa.Column("kind", sa.String(12), nullable=False),
        sa.Column("span_start", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("span_end", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("retrieval_keys", sa.JSON(), nullable=False))
    op.create_index("ix_reasonableness_terms_run_id", "reasonableness_terms", ["run_id"])

    op.create_table("reasonableness_guidelines",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("run_id", sa.String(36), sa.ForeignKey("reasonableness_runs.id"), nullable=False),
        sa.Column("parent_chunk_id", sa.String(64), nullable=False),
        sa.Column("doc_id", sa.String(80), nullable=True),
        sa.Column("heading_path", sa.String(300), nullable=True),
        sa.Column("parent_content", sa.Text(), nullable=False, server_default=""),
        sa.Column("matched_child_ids", sa.JSON(), nullable=False),
        sa.Column("relevance", sa.Float(), nullable=False, server_default="0"),
        sa.Column("relevance_label", sa.String(12), nullable=False, server_default="不相关"),
        sa.Column("scores", sa.JSON(), nullable=False),
        sa.Column("seeds", sa.JSON(), nullable=False),
        sa.Column("low_confidence", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.create_index("ix_reasonableness_guidelines_run_id", "reasonableness_guidelines", ["run_id"])

    op.create_table("reasonableness_findings",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("run_id", sa.String(36), sa.ForeignKey("reasonableness_runs.id"), nullable=False),
        sa.Column("code", sa.String(64), nullable=False),
        sa.Column("severity", sa.String(8), nullable=False, server_default="green"),
        sa.Column("factor", sa.String(24), nullable=False),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("location", sa.String(120), nullable=True),
        sa.Column("evidence", sa.JSON(), nullable=False),
        sa.Column("suggestion", sa.Text(), nullable=True),
        sa.Column("highlight_start", sa.Integer(), nullable=True),
        sa.Column("highlight_end", sa.Integer(), nullable=True),
        sa.Column("review_status", sa.String(16), nullable=False, server_default="open"))
    op.create_index("ix_reasonableness_findings_run_id", "reasonableness_findings", ["run_id"])


def downgrade():
    op.drop_table("reasonableness_findings")
    op.drop_table("reasonableness_guidelines")
    op.drop_table("reasonableness_terms")
    op.drop_table("reasonableness_runs")
