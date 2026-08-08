"""PostgreSQL-only schema objects.

SQLAlchemy metadata cannot express a generated `tsvector` column, GIN/BRIN indexes or a
conditional extension-backed table. Those live here as literal DDL so the migration and
the Postgres test harness apply exactly the same statements — one source of truth.
"""

from __future__ import annotations

EMBEDDING_DIM = 384

# Full-text search.
#
# The `simple` configuration is deliberate: an English stemmer mangles transliterated
# Hindi/Tamil/Telugu and esports slang ("clutched" → "clutch" is fine, "bakwas" is not a
# word it knows). Literal token matching is what this audience needs.
SEARCH_VECTOR_SQL = """
ALTER TABLE messages
ADD COLUMN IF NOT EXISTS search_vector tsvector
GENERATED ALWAYS AS (
    setweight(to_tsvector('simple', coalesce(message_text, '')), 'A') ||
    setweight(to_tsvector('simple', coalesce(author_name, '')), 'B')
) STORED
"""

POSTGRES_INDEXES: tuple[str, ...] = (
    "CREATE INDEX IF NOT EXISTS ix_messages_search_vector "
    "ON messages USING GIN (search_vector)",
    # BRIN is tiny and ideal for append-only, time-correlated columns.
    "CREATE INDEX IF NOT EXISTS ix_messages_timestamp_brin "
    "ON messages USING BRIN (timestamp) WITH (pages_per_range = 64)",
    "CREATE INDEX IF NOT EXISTS ix_messages_received_at_brin "
    "ON messages USING BRIN (received_at) WITH (pages_per_range = 64)",
    # The processing queue only ever scans PENDING rows.
    "CREATE INDEX IF NOT EXISTS ix_messages_processing_pending "
    "ON messages (id) WHERE processing_status = 'PENDING'",
    "CREATE INDEX IF NOT EXISTS ix_messages_session_sentiment "
    "ON messages (session_id, sentiment) "
    "WHERE is_spam = false AND is_deleted = false",
    "CREATE INDEX IF NOT EXISTS ix_sources_collecting_due "
    "ON sources (next_poll_at) WHERE is_collecting = true",
)

# Optional. A missing extension disables semantic search; it never fails a deploy.
PGVECTOR_EXTENSION_SQL = """
DO $$
BEGIN
    BEGIN
        CREATE EXTENSION IF NOT EXISTS vector;
    EXCEPTION WHEN OTHERS THEN
        RAISE NOTICE 'pgvector unavailable — semantic search disabled';
    END;
END $$;
"""

PGVECTOR_TABLE_SQL = f"""
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_extension WHERE extname = 'vector') THEN
        CREATE TABLE IF NOT EXISTS message_embeddings (
            message_id BIGINT PRIMARY KEY
                REFERENCES messages(id) ON DELETE CASCADE,
            embedding vector({EMBEDDING_DIM}) NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now()
        );
        CREATE INDEX IF NOT EXISTS ix_message_embeddings_hnsw
            ON message_embeddings USING hnsw (embedding vector_cosine_ops);
    END IF;
END $$;
"""


def postgres_extras() -> tuple[str, ...]:
    """Every Postgres-only statement, in application order."""
    return (
        SEARCH_VECTOR_SQL,
        *POSTGRES_INDEXES,
        PGVECTOR_EXTENSION_SQL,
        PGVECTOR_TABLE_SQL,
    )


DROP_STATEMENTS: tuple[str, ...] = (
    "DROP TABLE IF EXISTS message_embeddings",
    "DROP INDEX IF EXISTS ix_messages_search_vector",
    "DROP INDEX IF EXISTS ix_messages_timestamp_brin",
    "DROP INDEX IF EXISTS ix_messages_received_at_brin",
    "DROP INDEX IF EXISTS ix_messages_processing_pending",
    "DROP INDEX IF EXISTS ix_messages_session_sentiment",
    "DROP INDEX IF EXISTS ix_sources_collecting_due",
    "ALTER TABLE messages DROP COLUMN IF EXISTS search_vector",
)
