# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""Persist workstation round input and immutable document confirmations.

Revision ID: b926dcbe4721
Revises: a78597963083
"""
import sqlalchemy as sa
from alembic import op

revision = "b926dcbe4721"
down_revision = "a78597963083"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("rounds", sa.Column("occurred_at", sa.Float(), nullable=True))
    op.add_column("rounds", sa.Column("input_revision", sa.Integer(), nullable=False, server_default="0"))
    op.add_column("rounds", sa.Column("input_text", sa.Text(), nullable=False, server_default=""))
    op.add_column("rounds", sa.Column("updated_at", sa.Float(), nullable=False, server_default="0"))
    op.execute("UPDATE rounds SET occurred_at = created_at, updated_at = created_at")
    # SQLite can add a nullable inline reference without rebuilding a parent
    # table. Rebuilding would break existing revision / completion references.
    if op.get_bind().dialect.name == "sqlite":
        op.execute("ALTER TABLE clinical_documents ADD COLUMN round_id VARCHAR(36) REFERENCES rounds(id)")
    else:
        op.add_column("clinical_documents", sa.Column("round_id", sa.String(36), nullable=True))
        op.create_foreign_key("fk_documents_round_id", "clinical_documents", "rounds", ["round_id"], ["id"])
    op.add_column("clinical_documents", sa.Column("pending_note", sa.Text(), nullable=False, server_default=""))
    op.create_index("ix_clinical_documents_round_id", "clinical_documents", ["round_id"])
    op.add_column("document_revisions", sa.Column("pending_note", sa.Text(), nullable=False, server_default=""))
    op.create_table("document_confirmations",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("document_id", sa.String(36), sa.ForeignKey("clinical_documents.id"), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("revision_id", sa.String(36), sa.ForeignKey("document_revisions.id"), nullable=False),
        sa.Column("actor_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.Float(), nullable=False),
        sa.Column("patient_context", sa.JSON(), nullable=False),
        sa.Column("export_text", sa.Text(), nullable=False),
        sa.UniqueConstraint("document_id", "revision"))
    op.create_index("ix_document_confirmations_document_id", "document_confirmations", ["document_id"])


def downgrade():
    op.drop_table("document_confirmations")
    op.drop_column("document_revisions", "pending_note")
    op.drop_index("ix_clinical_documents_round_id", table_name="clinical_documents")
    if op.get_bind().dialect.name != "sqlite":
        op.drop_constraint("fk_documents_round_id", "clinical_documents", type_="foreignkey")
    op.drop_column("clinical_documents", "round_id")
    op.drop_column("clinical_documents", "pending_note")
    for column in ("updated_at", "input_text", "input_revision", "occurred_at"):
        op.drop_column("rounds", column)
