"""The full question-answering pipeline, timed step by step."""

from __future__ import annotations

import time
from dataclasses import dataclass, field

from psycopg_pool import AsyncConnectionPool

from app.llm import LLM
from app.rag.generation import NOT_FOUND, SYSTEM_PROMPT, build_user_prompt, parse_answer
from app.rag.retrieval import RetrievedChunk, retrieve


@dataclass
class Answer:
    question: str
    text: str
    answerable: bool
    sources: list[RetrievedChunk]  # what the LLM saw, numbered from 1
    cited: list[int]
    timings_ms: dict[str, int] = field(default_factory=dict)
    input_tokens: int = 0
    output_tokens: int = 0

    @property
    def cited_chunks(self) -> list[RetrievedChunk]:
        return [self.sources[n - 1] for n in self.cited]


async def answer_question(
    pool: AsyncConnectionPool,
    llm: LLM,
    question: str,
    *,
    mode: str,
    candidates: int,
    top_k: int,
    min_rerank_score: float,
    query_vector: list[float] | None = None,
) -> Answer:
    start = time.perf_counter()
    async with pool.connection() as conn:
        chunks = await retrieve(
            conn,
            llm,
            question,
            mode=mode,
            candidates=candidates,
            top_k=top_k,
            min_rerank_score=min_rerank_score,
            query_vector=query_vector,
        )
    retrieved_at = time.perf_counter()

    if not chunks:  # nothing relevant: answer without spending an LLM call
        return Answer(
            question, NOT_FOUND, False, [], [],
            {"retrieval": _ms(start, retrieved_at), "generation": 0,
             "total": _ms(start, retrieved_at)},
        )  # fmt: skip

    result = await llm.chat(SYSTEM_PROMPT, build_user_prompt(question, chunks))
    done = time.perf_counter()
    parsed = parse_answer(result.text, len(chunks))
    return Answer(
        question=question,
        text=parsed.text,
        answerable=parsed.answerable,
        sources=chunks,
        cited=parsed.cited if parsed.answerable else [],
        timings_ms={
            "retrieval": _ms(start, retrieved_at),
            "generation": _ms(retrieved_at, done),
            "total": _ms(start, done),
        },
        input_tokens=result.input_tokens,
        output_tokens=result.output_tokens,
    )


def _ms(a: float, b: float) -> int:
    return round((b - a) * 1000)
