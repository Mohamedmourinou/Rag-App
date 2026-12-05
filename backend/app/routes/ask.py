from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from app.config import Settings, get_settings
from app.deps import CurrentUser, current_user, get_llm, get_pool, supervisor
from app.rag.pipeline import answer_question

router = APIRouter(prefix="/api", tags=["assistant"])


class Question(BaseModel):
    question: str = Field(min_length=3, max_length=1000)


class Source(BaseModel):
    n: int
    chunk_id: int
    document_id: int
    title: str
    heading: str
    content: str
    cited: bool


class AskResponse(BaseModel):
    answer: str
    answerable: bool
    sources: list[Source]
    timings_ms: dict[str, int]


@router.post("/ask")
async def ask(
    body: Question,
    pool=Depends(get_pool),
    llm=Depends(get_llm),
    settings: Settings = Depends(get_settings),
    user: CurrentUser = Depends(current_user),
) -> AskResponse:
    result = await answer_question(
        pool,
        llm,
        body.question.strip(),
        mode=settings.retrieval_mode,
        candidates=settings.candidates,
        top_k=settings.top_k,
        min_rerank_score=settings.rerank_min_score,
    )
    async with pool.connection() as conn:
        await conn.execute(
            """INSERT INTO questions (user_id, question, answer, answerable, chunk_ids, latency_ms)
               VALUES (%s, %s, %s, %s, %s, %s)""",
            (
                user.id,
                result.question,
                result.text,
                result.answerable,
                [c.id for c in result.cited_chunks],
                result.timings_ms["total"],
            ),
        )
    cited = set(result.cited)
    return AskResponse(
        answer=result.text,
        answerable=result.answerable,
        sources=[
            Source(
                n=n,
                chunk_id=c.id,
                document_id=c.document_id,
                title=c.title,
                heading=c.heading,
                content=c.content,
                cited=n in cited,
            )
            for n, c in enumerate(result.sources, start=1)
        ],
        timings_ms=result.timings_ms,
    )


@router.get("/stats")
async def stats(pool=Depends(get_pool), _: CurrentUser = Depends(supervisor)) -> dict:
    """Usage over 7 days, and the latest unanswered questions: the knowledge base's gaps."""
    async with pool.connection() as conn:
        summary = await (
            await conn.execute(
                """SELECT count(*) AS questions,
                          count(*) FILTER (WHERE NOT answerable) AS unanswered,
                          coalesce(percentile_cont(0.5) WITHIN GROUP (ORDER BY latency_ms), 0)
                              AS median_latency_ms
                   FROM questions WHERE created_at > now() - interval '7 days'"""
            )
        ).fetchone()
        unanswered = await (
            await conn.execute(
                """SELECT question, created_at FROM questions WHERE NOT answerable
                   ORDER BY created_at DESC LIMIT 20"""
            )
        ).fetchall()
        top_documents = await (
            await conn.execute(
                """SELECT d.title, count(*) AS citations
                   FROM questions q, unnest(q.chunk_ids) AS cid
                   JOIN chunks c ON c.id = cid JOIN documents d ON d.id = c.document_id
                   WHERE q.created_at > now() - interval '7 days'
                   GROUP BY d.title ORDER BY citations DESC LIMIT 10"""
            )
        ).fetchall()
    return {**summary, "unanswered_questions": unanswered, "top_documents": top_documents}
