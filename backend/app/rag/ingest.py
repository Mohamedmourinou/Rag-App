"""Ingest a document: extract text, chunk, embed, store (replacing an older version)."""

from __future__ import annotations

import hashlib
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path

from psycopg_pool import AsyncConnectionPool

from app.llm import LLM
from app.rag.chunking import chunk_document, document_title, embedding_text, extract_text

ALLOWED_SUFFIXES = (".md", ".txt", ".pdf")


@dataclass
class IngestResult:
    document_id: int
    slug: str
    title: str
    n_chunks: int
    status: str  # created | updated | unchanged


def slugify(filename: str) -> str:
    stem = unicodedata.normalize("NFKD", Path(filename).stem.lower())
    stem = "".join(c for c in stem if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", "-", stem).strip("-") or "document"


async def ingest_document(
    pool: AsyncConnectionPool,
    llm: LLM,
    filename: str,
    data: bytes,
    *,
    uploaded_by: int | None = None,
    max_chars: int = 1200,
    overlap: int = 150,
) -> IngestResult:
    if Path(filename).suffix.lower() not in ALLOWED_SUFFIXES:
        raise ValueError(f"Formats acceptés : {', '.join(ALLOWED_SUFFIXES)}")
    slug = slugify(filename)
    content_hash = hashlib.sha256(data).hexdigest()

    async with pool.connection() as conn:
        existing = await (
            await conn.execute(
                "SELECT id, content_hash, n_chunks, title FROM documents WHERE slug = %s", (slug,)
            )
        ).fetchone()
    if existing and existing["content_hash"] == content_hash:
        return IngestResult(
            existing["id"], slug, existing["title"], existing["n_chunks"], "unchanged"
        )

    text = extract_text(filename, data)
    if not text.strip():
        raise ValueError("Aucun texte extractible dans ce document.")
    title = document_title(text, filename)
    chunks = chunk_document(text, title, max_chars=max_chars, overlap=overlap)
    search_texts = [embedding_text(title, c) for c in chunks]
    # Embed before opening the transaction: one batched call, no lock held meanwhile.
    vectors = await llm.embed(search_texts, "document")

    async with pool.connection() as conn, conn.transaction():
        if existing:
            doc_id = existing["id"]
            await conn.execute("DELETE FROM chunks WHERE document_id = %s", (doc_id,))
            await conn.execute(
                """UPDATE documents SET title = %s, filename = %s, content_hash = %s,
                   n_chunks = %s, uploaded_by = %s, created_at = now() WHERE id = %s""",
                (title, filename, content_hash, len(chunks), uploaded_by, doc_id),
            )
        else:
            row = await (
                await conn.execute(
                    """INSERT INTO documents (slug, title, filename, content_hash, n_chunks,
                       uploaded_by) VALUES (%s, %s, %s, %s, %s, %s) RETURNING id""",
                    (slug, title, filename, content_hash, len(chunks), uploaded_by),
                )
            ).fetchone()
            doc_id = row["id"]
        async with conn.cursor() as cur:
            await cur.executemany(
                """INSERT INTO chunks (document_id, ord, heading, content, search_text, embedding)
                   VALUES (%s, %s, %s, %s, %s, %s)""",
                [
                    (doc_id, c.ord, c.heading, c.content, s, v)
                    for c, s, v in zip(chunks, search_texts, vectors, strict=True)
                ],
            )
    return IngestResult(doc_id, slug, title, len(chunks), "updated" if existing else "created")


async def ingest_folder(pool, llm, folder: str | Path, **kwargs) -> list[IngestResult]:
    results = []
    for path in sorted(Path(folder).iterdir()):
        if path.suffix.lower() in ALLOWED_SUFFIXES:
            results.append(await ingest_document(pool, llm, path.name, path.read_bytes(), **kwargs))
    return results
