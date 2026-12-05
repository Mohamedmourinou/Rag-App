"""Evaluate retrieval and answers on the reference questions (evals/dataset.json).

    cd backend && uv run python ../evals/run.py                  # full evaluation
    cd backend && uv run python ../evals/run.py --no-generation  # retrieval only

1. Retrieval, for each mode (vector, keyword, hybrid, hybrid_rerank), on the questions
   that have an answer in the knowledge base: hit@5, recall@5, MRR.
2. Answers, for the modes given in --generate (default: hybrid and hybrid_rerank):
   - correct: every expected fact (number, key words) is in the answer;
   - citations: share of cited sources that belong to an expected article;
   - abstention: questions outside the knowledge base must be refused,
     the others must not be (false refusals).

Calls are paced for Cohere trial keys (10 reranks and 20 chats per minute).
Writes evals/results/<model>.json and .md.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import re
import statistics
import sys
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

EVALS = Path(__file__).resolve().parent
ROOT = EVALS.parent
sys.path[:0] = [str(ROOT / "backend"), str(ROOT)]

from app.config import get_settings  # noqa: E402
from app.db import create_pool  # noqa: E402
from app.llm import build_llm  # noqa: E402
from app.rag.generation import SYSTEM_PROMPT, build_user_prompt, parse_answer  # noqa: E402
from app.rag.ingest import ingest_folder  # noqa: E402
from app.rag.retrieval import MODES, retrieve  # noqa: E402
from evals.scoring import from_json, missing  # noqa: E402

_CITATIONS = re.compile(r"\[\d+(?:\s*[,;]\s*\d+)*\]")


class Paced:
    """Wraps an LLM and spaces out rerank and chat calls (provider rate limits)."""

    def __init__(self, llm, rerank_per_min: float, chat_per_min: float) -> None:
        self.llm = llm
        self.gaps = {"rerank": 60 / rerank_per_min, "chat": 60 / chat_per_min}
        self.last = {"rerank": 0.0, "chat": 0.0}

    async def _wait(self, kind: str) -> None:
        delay = self.last[kind] + self.gaps[kind] - time.monotonic()
        if delay > 0:
            await asyncio.sleep(delay)
        self.last[kind] = time.monotonic()

    async def embed(self, texts, input_type):
        return await self.llm.embed(texts, input_type)

    async def rerank(self, query, documents):
        await self._wait("rerank")
        return await self.llm.rerank(query, documents)

    async def chat(self, system, user):
        await self._wait("chat")
        return await self.llm.chat(system, user)


@dataclass
class Row:
    id: str
    type: str
    mode: str
    retrieved: list[str] = field(default_factory=list)  # article slugs, in rank order
    hit: bool | None = None
    recall: float | None = None
    rr: float | None = None
    answer: str | None = None
    answerable: bool | None = None
    correct: bool | None = None
    missing: list[str] = field(default_factory=list)
    cited: list[str] = field(default_factory=list)
    citation_precision: float | None = None
    retrieval_ms: int = 0
    generation_ms: int = 0


def retrieval_metrics(row: Row, expected: list[str]) -> None:
    if not expected:
        return
    found = [slug for slug in dict.fromkeys(row.retrieved)]  # unique, rank order kept
    row.hit = any(s in expected for s in found)
    row.recall = len(set(found) & set(expected)) / len(set(expected))
    rank = next((i for i, s in enumerate(found, start=1) if s in expected), None)
    row.rr = 1 / rank if rank else 0.0


def pct(values) -> str:
    values = [v for v in values if v is not None]
    if not values:
        return "—"
    return f"{100 * sum(values) / len(values):.0f} %"


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--modes", nargs="*", default=list(MODES))
    parser.add_argument("--generate", nargs="*", default=["hybrid", "hybrid_rerank"])
    parser.add_argument("--no-generation", action="store_true")
    parser.add_argument("--rerank-per-min", type=float, default=10)
    parser.add_argument("--chat-per-min", type=float, default=20)
    args = parser.parse_args()

    settings = get_settings()
    llm = Paced(build_llm(settings), args.rerank_per_min, args.chat_per_min)
    dataset = json.loads((EVALS / "dataset.json").read_text())
    pool = await create_pool(settings.database_url, settings.embedding_dim)
    await ingest_folder(
        pool,
        llm.llm,
        ROOT / "kb",
        max_chars=settings.chunk_max_chars,
        overlap=settings.chunk_overlap_chars,
    )

    # One batched embedding call for every question, shared by all modes.
    vectors = await llm.embed([q["question"] for q in dataset], "query")
    rows: list[Row] = []
    generate = set() if args.no_generation else set(args.generate)

    for mode in args.modes:
        for q, vector in zip(dataset, vectors, strict=True):
            if mode not in generate and q["type"] == "unanswerable":
                continue  # retrieval metrics need an expected article
            row = Row(q["id"], q["type"], mode)
            start = time.perf_counter()
            async with pool.connection() as conn:
                chunks = await retrieve(
                    conn,
                    llm,
                    q["question"],
                    mode=mode,
                    candidates=settings.candidates,
                    top_k=settings.top_k,
                    min_rerank_score=settings.rerank_min_score,
                    query_vector=vector,
                )
            row.retrieval_ms = round((time.perf_counter() - start) * 1000)
            row.retrieved = [c.slug for c in chunks]
            retrieval_metrics(row, q["sources"])

            if mode in generate:
                start = time.perf_counter()
                if chunks:
                    result = await llm.chat(SYSTEM_PROMPT, build_user_prompt(q["question"], chunks))
                    parsed = parse_answer(result.text, len(chunks))
                else:
                    parsed = parse_answer("Je ne trouve pas cette information", 0)
                row.generation_ms = round((time.perf_counter() - start) * 1000)
                row.answer, row.answerable = parsed.text, parsed.answerable
                row.cited = [chunks[n - 1].slug for n in parsed.cited]
                if q["type"] != "unanswerable" and parsed.answerable:
                    gaps = missing(
                        _CITATIONS.sub(" ", parsed.text), [from_json(f) for f in q["facts"]]
                    )
                    row.missing = [str(g) for g in gaps]
                    row.correct = not gaps
                    if row.cited:
                        ok = sum(s in q["sources"] for s in row.cited)
                        row.citation_precision = ok / len(row.cited)
                elif q["type"] != "unanswerable":
                    row.correct = False  # refused although the answer exists
            rows.append(row)
            print(f"{mode:14} {q['id']}  hit={row.hit}  correct={row.correct}", flush=True)

    await pool.close()
    report = render(settings, rows, dataset)
    out = EVALS / "results"
    out.mkdir(exist_ok=True)
    name = re.sub(r"[^A-Za-z0-9_.-]+", "_", settings.generation_model)
    (out / f"{name}.md").write_text(report)
    (out / f"{name}.json").write_text(
        json.dumps([r.__dict__ for r in rows], ensure_ascii=False, indent=2)
    )
    print("\n" + report)


def render(settings, rows: list[Row], dataset: list[dict]) -> str:
    n_answerable = sum(q["type"] != "unanswerable" for q in dataset)
    n_unanswerable = len(dataset) - n_answerable
    lines = [
        "# Évaluation du RAG",
        "",
        f"{datetime.now(UTC):%Y-%m-%d} · embeddings `{settings.embedding_model}` · "
        f"reranker `{settings.rerank_model}` · génération `{settings.generation_model}` · "
        f"top {settings.top_k} · {n_answerable} questions avec réponse, "
        f"{n_unanswerable} hors base",
        "",
        "## Recherche (questions avec réponse)",
        "",
        "| Mode | hit@5 | recall@5 | MRR | latence médiane |",
        "|---|---|---|---|---|",
    ]
    modes = list(dict.fromkeys(r.mode for r in rows))
    for mode in modes:
        rs = [r for r in rows if r.mode == mode and r.hit is not None]
        if not rs:
            continue
        lines.append(
            f"| {mode} | {pct([r.hit for r in rs])} | {pct([r.recall for r in rs])} | "
            f"{statistics.mean(r.rr for r in rs):.2f} | "
            f"{statistics.median(r.retrieval_ms for r in rs):.0f} ms |"
        )
    gen_modes = [m for m in modes if any(r.answer is not None for r in rows if r.mode == m)]
    if gen_modes:
        lines += [
            "",
            "## Réponses",
            "",
            "| Mode | réponses correctes | citations justes | refus corrects (hors base) | "
            "refus à tort | latence médiane totale |",
            "|---|---|---|---|---|---|",
        ]
        for mode in gen_modes:
            rs = [r for r in rows if r.mode == mode and r.answer is not None]
            answerable = [r for r in rs if r.type != "unanswerable"]
            outside = [r for r in rs if r.type == "unanswerable"]
            lines.append(
                f"| {mode} | {pct([r.correct for r in answerable])} | "
                f"{pct([r.citation_precision for r in answerable])} | "
                f"{pct([not r.answerable for r in outside])} | "
                f"{pct([not r.answerable for r in answerable])} | "
                f"{statistics.median(r.retrieval_ms + r.generation_ms for r in rs):.0f} ms |"
            )
        lines += ["", "## Par type de question (réponses correctes)", ""]
        types = list(dict.fromkeys(q["type"] for q in dataset if q["type"] != "unanswerable"))
        lines += ["| Mode | " + " | ".join(types) + " |", "|---|" + "---|" * len(types)]
        for mode in gen_modes:
            cells = [
                pct([r.correct for r in rows if r.mode == mode and r.type == t]) for t in types
            ]
            lines.append(f"| {mode} | " + " | ".join(cells) + " |")
        lines += ["", "## Échecs", ""]
        for r in rows:
            if r.answer is None:
                continue
            wrong_refusal = r.type == "unanswerable" and r.answerable
            if r.correct is False or wrong_refusal:
                why = (
                    "a répondu hors base"
                    if wrong_refusal
                    else (f"manque : {', '.join(r.missing)}" if r.missing else "refus à tort")
                )
                lines.append(f"- `{r.mode}` `{r.id}` : {why}. Réponse : {r.answer[:220]!r}")
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    asyncio.run(main())
