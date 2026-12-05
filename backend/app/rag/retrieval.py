"""Retrieval: vector search, keyword search, hybrid fusion (RRF), reranking.

Modes, compared in the evaluation:
- vector:        cosine similarity on embeddings (pgvector, HNSW index)
- keyword:       PostgreSQL full-text search, French stemming
- hybrid:        both lists fused with Reciprocal Rank Fusion
- hybrid_rerank: hybrid candidates re-scored by a cross-encoder reranker; chunks under
                 a relevance threshold are dropped (none left = "not in the knowledge base")
"""

from __future__ import annotations

from dataclasses import dataclass, field

from psycopg import AsyncConnection

from app.llm import LLM

MODES = ("vector", "keyword", "hybrid", "hybrid_rerank")
RRF_K = 60

_COLUMNS = """c.id, c.document_id, d.slug, d.title, c.heading, c.content, c.search_text"""


@dataclass
class RetrievedChunk:
    id: int
    document_id: int
    slug: str
    title: str
    heading: str
    content: str
    search_text: str
    scores: dict[str, float] = field(default_factory=dict)


def _rows_to_chunks(rows, score_name: str) -> list[RetrievedChunk]:
    out = []
    for row in rows:
        score = row.pop("score")
        out.append(RetrievedChunk(**row, scores={score_name: float(score)}))
    return out


async def vector_search(conn: AsyncConnection, query_vector, limit: int) -> list[RetrievedChunk]:
    rows = await (
        await conn.execute(
            f"""SELECT {_COLUMNS}, 1 - (c.embedding <=> %(v)s::vector) AS score
                FROM chunks c JOIN documents d ON d.id = c.document_id
                ORDER BY c.embedding <=> %(v)s::vector
                LIMIT %(n)s""",
            {"v": query_vector, "n": limit},
        )
    ).fetchall()
    return _rows_to_chunks(rows, "vector")


async def keyword_search(conn: AsyncConnection, query: str, limit: int) -> list[RetrievedChunk]:
    # plainto_tsquery ANDs every word, which rarely matches a whole question:
    # OR the stemmed words instead and let the ranking favour chunks matching more.
    rows = await (
        await conn.execute(
            f"""WITH q AS (
                    SELECT replace(plainto_tsquery('french', %(q)s)::text, '&', '|')::tsquery AS q
                )
                SELECT {_COLUMNS}, ts_rank_cd(c.tsv, q.q) AS score
                FROM chunks c JOIN documents d ON d.id = c.document_id, q
                WHERE c.tsv @@ q.q
                ORDER BY score DESC
                LIMIT %(n)s""",
            {"q": query, "n": limit},
        )
    ).fetchall()
    return _rows_to_chunks(rows, "keyword")


def reciprocal_rank_fusion(
    *ranked_lists: list[RetrievedChunk], k: int = RRF_K
) -> list[RetrievedChunk]:
    """Fuse rankings: score = sum of 1 / (k + rank). Robust to incomparable score scales."""
    fused: dict[int, RetrievedChunk] = {}
    for ranked in ranked_lists:
        for rank, chunk in enumerate(ranked, start=1):
            kept = fused.setdefault(chunk.id, chunk)
            if kept is not chunk:
                kept.scores.update(chunk.scores)
            kept.scores["rrf"] = kept.scores.get("rrf", 0.0) + 1.0 / (k + rank)
    return sorted(fused.values(), key=lambda c: c.scores["rrf"], reverse=True)


async def retrieve(
    conn: AsyncConnection,
    llm: LLM,
    question: str,
    *,
    mode: str = "hybrid_rerank",
    candidates: int = 20,
    top_k: int = 5,
    min_rerank_score: float = 0.1,
    query_vector: list[float] | None = None,
) -> list[RetrievedChunk]:
    if mode not in MODES:
        raise ValueError(f"Unknown retrieval mode {mode!r}, expected one of {MODES}")
    if mode != "keyword" and query_vector is None:
        query_vector = (await llm.embed([question], "query"))[0]

    if mode == "vector":
        return await vector_search(conn, query_vector, top_k)
    if mode == "keyword":
        return await keyword_search(conn, question, top_k)

    fused = reciprocal_rank_fusion(
        await vector_search(conn, query_vector, candidates),
        await keyword_search(conn, question, candidates),
    )
    if mode == "hybrid":
        return fused[:top_k]

    pool = fused[:candidates]
    scores = await llm.rerank(question, [c.search_text for c in pool])
    for chunk, score in zip(pool, scores, strict=True):
        chunk.scores["rerank"] = score
    ranked = sorted(pool, key=lambda c: c.scores["rerank"], reverse=True)
    return [c for c in ranked if c.scores["rerank"] >= min_rerank_score][:top_k]
