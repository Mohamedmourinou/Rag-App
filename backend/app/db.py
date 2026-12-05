"""PostgreSQL access: one database for users, documents, chunks, vectors and full-text."""

from __future__ import annotations

from pgvector.psycopg import register_vector_async
from psycopg import AsyncConnection
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool


def schema_sql(embedding_dim: int) -> str:
    return f"""
    CREATE EXTENSION IF NOT EXISTS vector;

    CREATE TABLE IF NOT EXISTS users (
        id            SERIAL PRIMARY KEY,
        email         TEXT NOT NULL UNIQUE,
        password_hash TEXT NOT NULL,
        role          TEXT NOT NULL CHECK (role IN ('agent', 'supervisor')),
        created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
    );

    CREATE TABLE IF NOT EXISTS documents (
        id           SERIAL PRIMARY KEY,
        slug         TEXT NOT NULL UNIQUE,
        title        TEXT NOT NULL,
        filename     TEXT NOT NULL,
        content_hash TEXT NOT NULL,
        n_chunks     INT NOT NULL DEFAULT 0,
        uploaded_by  INT REFERENCES users(id) ON DELETE SET NULL,
        created_at   TIMESTAMPTZ NOT NULL DEFAULT now()
    );

    CREATE TABLE IF NOT EXISTS chunks (
        id          SERIAL PRIMARY KEY,
        document_id INT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
        ord         INT NOT NULL,
        heading     TEXT NOT NULL DEFAULT '',
        content     TEXT NOT NULL,
        search_text TEXT NOT NULL,  -- title + heading + content: what is embedded
        embedding   vector({embedding_dim}) NOT NULL,
        -- French stemming for the keyword retriever.
        tsv tsvector GENERATED ALWAYS AS (to_tsvector('french', search_text)) STORED
    );
    CREATE INDEX IF NOT EXISTS chunks_embedding_hnsw
        ON chunks USING hnsw (embedding vector_cosine_ops);
    CREATE INDEX IF NOT EXISTS chunks_tsv_gin ON chunks USING gin (tsv);
    CREATE INDEX IF NOT EXISTS chunks_document ON chunks (document_id);

    -- Every question is logged: unanswered ones show the gaps of the knowledge base.
    CREATE TABLE IF NOT EXISTS questions (
        id          SERIAL PRIMARY KEY,
        user_id     INT REFERENCES users(id) ON DELETE SET NULL,
        question    TEXT NOT NULL,
        answer      TEXT NOT NULL,
        answerable  BOOLEAN NOT NULL,
        chunk_ids   INT[] NOT NULL DEFAULT '{{}}',
        latency_ms  INT NOT NULL,
        created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
    );
    CREATE INDEX IF NOT EXISTS questions_created ON questions (created_at DESC);
    """


async def _configure(conn: AsyncConnection) -> None:
    await register_vector_async(conn)


async def create_pool(database_url: str, embedding_dim: int) -> AsyncConnectionPool:
    # The extension must exist before pgvector types can be registered on connections.
    async with await AsyncConnection.connect(database_url, autocommit=True) as conn:
        await conn.execute(schema_sql(embedding_dim))
    pool = AsyncConnectionPool(
        database_url,
        min_size=1,
        max_size=10,
        open=False,
        configure=_configure,
        kwargs={"row_factory": dict_row},
    )
    await pool.open(wait=True)
    return pool
