from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=(ROOT / ".env", ".env"), extra="ignore")

    database_url: str = "postgresql://rag:rag@localhost:5434/rag"

    # LLM provider: "cohere" (real) or "fake" (offline, deterministic: tests and demos).
    llm_provider: str = "cohere"
    cohere_api_key: str | None = None
    embedding_model: str = "embed-v4.0"
    embedding_dim: int = 1024
    rerank_model: str = "rerank-v3.5"
    generation_model: str = "command-a-03-2025"
    generation_temperature: float = 0.1

    # Retrieval
    retrieval_mode: str = "hybrid_rerank"  # vector | keyword | hybrid | hybrid_rerank
    candidates: int = Field(default=20, ge=1, le=100)  # per retriever, before fusion
    top_k: int = Field(default=5, ge=1, le=20)  # chunks sent to the LLM
    rerank_min_score: float = 0.1  # below: the chunk is considered irrelevant

    # Chunking
    chunk_max_chars: int = 1200
    chunk_overlap_chars: int = 150
    max_upload_mb: int = 10

    # Auth
    jwt_secret: str = "change-me-in-production"
    jwt_hours: int = 8  # one shift
    admin_email: str = "superviseur@lumio.example"
    admin_password: str = "superviseur"

    # Demo: ingest this folder at startup when the knowledge base is empty.
    seed_kb_dir: str | None = None
    cors_origins: list[str] = ["http://localhost:5173", "http://localhost:3000"]


@lru_cache
def get_settings() -> Settings:
    return Settings()
