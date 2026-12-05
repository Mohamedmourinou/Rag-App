"""LLM providers behind one small interface: embeddings, reranking, chat.

- CohereLLM: the real provider (embed-v4.0, rerank-v3.5, Command A).
- FakeLLM: deterministic and offline (bag-of-words hashing). Used by the tests and to
  run the whole app without an API key; its answers are crude but correctly cited.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import math
import re
import unicodedata
from dataclasses import dataclass
from typing import Literal, Protocol

log = logging.getLogger(__name__)

InputType = Literal["document", "query"]


@dataclass
class ChatResult:
    text: str
    input_tokens: int = 0
    output_tokens: int = 0


class LLM(Protocol):
    async def embed(self, texts: list[str], input_type: InputType) -> list[list[float]]: ...

    async def rerank(self, query: str, documents: list[str]) -> list[float]:
        """Relevance score in [0, 1] of each document, in the input order."""
        ...

    async def chat(self, system: str, user: str) -> ChatResult: ...


async def _with_retries(call, *, attempts: int = 5):
    """Retry on rate limits and transient server errors, with exponential backoff."""
    import cohere

    retryable = (
        cohere.errors.TooManyRequestsError,
        cohere.errors.ServiceUnavailableError,
        cohere.errors.InternalServerError,
    )
    for attempt in range(attempts):
        try:
            return await call()
        except retryable as exc:
            if attempt == attempts - 1:
                raise
            delay = min(2 ** (attempt + 2), 60)  # 4, 8, 16, 32 s
            log.warning("%s, retry in %d s", type(exc).__name__, delay)
            await asyncio.sleep(delay)


class CohereLLM:
    EMBED_BATCH = 96  # API limit per call

    def __init__(
        self,
        api_key: str,
        embedding_model: str,
        embedding_dim: int,
        rerank_model: str,
        generation_model: str,
        temperature: float,
    ) -> None:
        import cohere

        self.client = cohere.AsyncClientV2(api_key=api_key)
        self.embedding_model = embedding_model
        self.embedding_dim = embedding_dim
        self.rerank_model = rerank_model
        self.generation_model = generation_model
        self.temperature = temperature

    async def embed(self, texts: list[str], input_type: InputType) -> list[list[float]]:
        vectors: list[list[float]] = []
        for start in range(0, len(texts), self.EMBED_BATCH):
            batch = texts[start : start + self.EMBED_BATCH]
            resp = await _with_retries(
                lambda batch=batch: self.client.embed(
                    model=self.embedding_model,
                    texts=batch,
                    input_type="search_document" if input_type == "document" else "search_query",
                    embedding_types=["float"],
                    output_dimension=self.embedding_dim,
                )
            )
            vectors.extend(resp.embeddings.float_)
        return vectors

    async def rerank(self, query: str, documents: list[str]) -> list[float]:
        if not documents:
            return []
        resp = await _with_retries(
            lambda: self.client.rerank(
                model=self.rerank_model, query=query, documents=documents, top_n=len(documents)
            )
        )
        scores = [0.0] * len(documents)
        for result in resp.results:
            scores[result.index] = result.relevance_score
        return scores

    async def chat(self, system: str, user: str) -> ChatResult:
        resp = await _with_retries(
            lambda: self.client.chat(
                model=self.generation_model,
                messages=[
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
                temperature=self.temperature,
            )
        )
        text = "".join(part.text for part in resp.message.content if part.type == "text")
        billed = resp.usage.billed_units if resp.usage else None
        return ChatResult(
            text=text,
            input_tokens=int(getattr(billed, "input_tokens", 0) or 0),
            output_tokens=int(getattr(billed, "output_tokens", 0) or 0),
        )


# --- Offline fake -----------------------------------------------------------------------

_WORD = re.compile(r"[a-z0-9]+")
_STOPWORDS = frozenset(
    [
        "le",
        "la",
        "les",
        "un",
        "une",
        "des",
        "de",
        "du",
        "d",
        "l",
        "a",
        "au",
        "aux",
        "et",
        "ou",
        "en",
        "est",
        "il",
        "elle",
        "on",
        "je",
        "tu",
        "nous",
        "vous",
        "ils",
        "que",
        "qui",
        "quoi",
        "quel",
        "quelle",
        "quels",
        "quelles",
        "pour",
        "par",
        "sur",
        "dans",
        "avec",
        "sans",
        "ce",
        "cet",
        "cette",
        "ses",
        "son",
        "sa",
        "mon",
        "ma",
        "mes",
        "ne",
        "pas",
        "plus",
        "se",
        "s",
        "y",
        "combien",
        "comment",
        "est-ce",
    ]
)


def tokens(text: str) -> list[str]:
    plain = unicodedata.normalize("NFKD", text.lower())
    plain = "".join(c for c in plain if not unicodedata.combining(c))
    return [t for t in _WORD.findall(plain) if t not in _STOPWORDS and len(t) > 1]


class FakeLLM:
    """Deterministic stand-in: hashed bag-of-words embeddings, overlap reranking."""

    def __init__(self, embedding_dim: int = 1024) -> None:
        self.embedding_dim = embedding_dim

    def _vector(self, text: str) -> list[float]:
        vec = [0.0] * self.embedding_dim
        for tok in tokens(text):
            h = int(hashlib.md5(tok[:6].encode()).hexdigest(), 16)  # crude stemming
            vec[h % self.embedding_dim] += 1.0
        norm = math.sqrt(sum(v * v for v in vec)) or 1.0
        return [v / norm for v in vec]

    async def embed(self, texts: list[str], input_type: InputType) -> list[list[float]]:
        return [self._vector(t) for t in texts]

    async def rerank(self, query: str, documents: list[str]) -> list[float]:
        q = {t[:6] for t in tokens(query)}
        scores = []
        for doc in documents:
            d = {t[:6] for t in tokens(doc)}
            scores.append(len(q & d) / len(q) if q else 0.0)
        return scores

    async def chat(self, system: str, user: str) -> ChatResult:
        # The prompt lists sources as "[n] ..." blocks: answer from the first one.
        match = re.search(r"^\[1\][^\n]*\n(.+?)(?:\n\n|\Z)", user, re.S | re.M)
        if not match:
            from app.rag.generation import NOT_FOUND

            return ChatResult(text=NOT_FOUND)
        first_sentence = re.split(r"(?<=[.!?])\s", match.group(1).strip())[0]
        return ChatResult(text=f"{first_sentence} [1]")


def build_llm(settings) -> LLM:
    if settings.llm_provider == "fake":
        return FakeLLM(settings.embedding_dim)
    if settings.llm_provider == "cohere":
        if not settings.cohere_api_key:
            raise RuntimeError("COHERE_API_KEY is missing (or set LLM_PROVIDER=fake).")
        return CohereLLM(
            settings.cohere_api_key,
            settings.embedding_model,
            settings.embedding_dim,
            settings.rerank_model,
            settings.generation_model,
            settings.generation_temperature,
        )
    raise RuntimeError(f"Unknown LLM_PROVIDER: {settings.llm_provider}")
