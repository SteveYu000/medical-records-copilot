# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""Add imaging provenance/confirmation fields and the review evidence snapshot.

Revision ID: n4o5p6q7r8s9
Revises: m3n4o5p6q7r8
"""

import sqlalchemy as sa
from alembic import op

revision = "n4o5p6q7r8s9"
down_revision = "m3n4o5p6q7r8"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("imaging_studies") as batch:
        batch.add_column(sa.Column("document_id", sa.String(36), nullable=True))
        batch.add_column(sa.Column("reviewer_id", sa.String(36), nullable=True))
        batch.add_column(sa.Column("note", sa.Text(), nullable=False, server_default=""))
        batch.add_column(sa.Column("prompt_version", sa.String(40), nullable=False, server_default=""))
        batch.add_column(sa.Column("request_id", sa.String(120), nullable=False, server_default=""))
        batch.add_column(sa.Column("sha256", sa.String(64), nullable=False, server_default=""))
        batch.add_column(sa.Column("mime", sa.String(64), nullable=False, server_default=""))
        batch.add_column(sa.Column("width", sa.Integer(), nullable=False, server_default="0"))
        batch.add_column(sa.Column("height", sa.Integer(), nullable=False, server_default="0"))
        batch.add_column(sa.Column("original_width", sa.Integer(), nullable=False, server_default="0"))
        batch.add_column(sa.Column("original_height", sa.Integer(), nullable=False, server_default="0"))
        batch.add_column(sa.Column("bytes", sa.Integer(), nullable=False, server_default="0"))
        batch.add_column(sa.Column("raw_output", sa.Text(), nullable=False, server_default=""))
        batch.add_column(sa.Column("quality", sa.String(24), nullable=False, server_default=""))
        batch.add_column(sa.Column("status", sa.String(16), nullable=False, server_default="draft"))
        batch.add_column(sa.Column("error_code", sa.String(40), nullable=False, server_default=""))
        batch.add_column(sa.Column("latency_ms", sa.Integer(), nullable=False, server_default="0"))
        batch.add_column(sa.Column("reviewed_at", sa.Float(), nullable=True))
        batch.create_foreign_key("fk_imaging_studies_document_id", "clinical_documents",
                                 ["document_id"], ["id"])
        batch.create_foreign_key("fk_imaging_studies_reviewer_id", "users", ["reviewer_id"], ["id"])
        batch.create_index("ix_imaging_studies_document_id", ["document_id"])
        batch.create_index("ix_imaging_studies_status", ["status"])
        batch.create_index("ix_imaging_studies_sha256", ["sha256"])
        batch.create_index("ix_imaging_studies_encounter_hash", ["encounter_id", "sha256"])
    with op.batch_alter_table("reasonableness_runs") as batch:
        batch.add_column(sa.Column("imaging_evidence", sa.JSON(), nullable=True))


def downgrade():
    with op.batch_alter_table("reasonableness_runs") as batch:
        batch.drop_column("imaging_evidence")
    with op.batch_alter_table("imaging_studies") as batch:
        batch.drop_index("ix_imaging_studies_encounter_hash")
        batch.drop_index("ix_imaging_studies_sha256")
        batch.drop_index("ix_imaging_studies_status")
        batch.drop_index("ix_imaging_studies_document_id")
        for name in ("reviewed_at", "latency_ms", "error_code", "status", "quality", "raw_output",
                     "bytes", "original_height", "original_width", "height", "width", "mime", "sha256",
                     "request_id", "prompt_version", "note", "reviewer_id", "document_id"):
            batch.drop_column(name)

