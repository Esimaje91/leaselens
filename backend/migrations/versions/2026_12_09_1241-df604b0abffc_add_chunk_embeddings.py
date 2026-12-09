"""add chunk embeddings

Revision ID: df604b0abffc
Revises: 03a53415dba3
Create Date: 2026-12-09 12:41:00

Enables the pgvector extension (shipped in the pgvector/pgvector Docker image) and adds
chunk_embeddings: one vector per (chunk, embedding model).

The downgrade drops the table but leaves the extension installed: other objects may use it, and an
installed but unused extension is harmless.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import Vector

# revision identifiers, used by Alembic.
revision: str = "df604b0abffc"
down_revision: str | Sequence[str] | None = "03a53415dba3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.create_table(
        "chunk_embeddings",
        sa.Column("chunk_id", sa.Uuid(), nullable=False),
        sa.Column("model", sa.String(length=128), nullable=False),
        sa.Column("embedding", Vector(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["chunk_id"],
            ["chunks.id"],
            name=op.f("fk_chunk_embeddings_chunk_id_chunks"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("chunk_id", "model", name=op.f("pk_chunk_embeddings")),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_table("chunk_embeddings")
