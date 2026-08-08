"""Enable pgvector-backed semantic search if the extension is now available

The baseline migration creates `message_embeddings` only when the `vector` extension
exists, because a deployment must not fail just because pgvector is absent. That leaves
a gap: an operator who installs pgvector *later* would otherwise have to rebuild the
database to pick it up.

This revision closes that gap. It re-runs the same conditional setup, so:

  * pgvector present, table missing  → extension + table + HNSW index created
  * pgvector present, table already there → no-op (every statement is IF NOT EXISTS)
  * pgvector still absent → no-op, semantic search stays off, full-text unaffected

Re-runnable by design: `alembic downgrade 0001_initial && alembic upgrade head` is the
supported way to pick up a newly installed pgvector, and it touches nothing else.

Revision ID: 0003_enable_pgvector
Revises: 0001_initial
Create Date: 2026-08-08
"""

from __future__ import annotations

import logging
from typing import Sequence, Union

from alembic import op
from sqlalchemy import text

revision: str = "0003_enable_pgvector"
down_revision: Union[str, None] = "0001_initial"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

log = logging.getLogger("alembic.runtime.migration")


def upgrade() -> None:
    from app.models.ddl import PGVECTOR_EXTENSION_SQL, PGVECTOR_TABLE_SQL

    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return

    op.execute(PGVECTOR_EXTENSION_SQL)
    op.execute(PGVECTOR_TABLE_SQL)

    enabled = bind.execute(
        text("SELECT 1 FROM pg_extension WHERE extname = 'vector'")
    ).first()
    if enabled:
        log.info("pgvector enabled — semantic search is available")
    else:
        log.info(
            "pgvector not installed on this server — semantic search stays disabled, "
            "full-text search is unaffected"
        )


def downgrade() -> None:
    # Deliberately not dropping message_embeddings: 0001 owns that table's lifecycle,
    # and destroying stored vectors on a routine downgrade would be a nasty surprise.
    pass
