# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""Keep document wording edits and their terminology evidence.

Revision ID: j0k1l2m3n4o5
Revises: i9j0k1l2m3n4
"""

import sqlalchemy as sa
from alembic import op

revision = "j0k1l2m3n4o5"
down_revision = "i9j0k1l2m3n4"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("document_generations") as batch:
        batch.add_column(sa.Column("normalization", sa.JSON(), nullable=False, server_default="{}"))


def downgrade():
    with op.batch_alter_table("document_generations") as batch:
        batch.drop_column("normalization")
