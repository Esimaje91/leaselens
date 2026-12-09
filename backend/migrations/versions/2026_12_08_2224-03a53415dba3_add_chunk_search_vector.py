"""add chunk search vector

Revision ID: 03a53415dba3
Revises: ec28d5a02ca7
Create Date: 2026-12-08 22:24:33.733204

Adds chunks.search_vector, a STORED generated tsvector (title words weighted 'A', body 'D').
PostgreSQL computes it for existing rows when the column is added, so documents stored before this
migration become searchable without re-chunking.

No GIN index: search is always scoped to one document's chunks, which the
(document_id, chunk_index) unique index already finds; an index on the vector would only help
searches across many documents.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "03a53415dba3"
down_revision: str | Sequence[str] | None = "ec28d5a02ca7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Frozen copy of the expression in leaselens.db.models: migrations must not change when the
# model does. A future change to the expression needs a new migration.
SEARCH_VECTOR = (
    "setweight(to_tsvector('english', coalesce(section_title, '')), 'A') || "
    "setweight(to_tsvector('english', text), 'D')"
)


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        "chunks",
        sa.Column(
            "search_vector",
            postgresql.TSVECTOR(),
            sa.Computed(SEARCH_VECTOR, persisted=True),
            nullable=False,
        ),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column("chunks", "search_vector")
