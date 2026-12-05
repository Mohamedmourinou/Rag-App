"""FastAPI application: assistant for call-center agents (RAG over the knowledge base)."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config import get_settings
from app.db import create_pool
from app.llm import build_llm
from app.rag.ingest import ingest_folder
from app.routes import ask, auth, documents

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
log = logging.getLogger("app")


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    app.state.pool = await create_pool(settings.database_url, settings.embedding_dim)
    app.state.llm = build_llm(settings)
    await auth.ensure_admin(app.state.pool, settings.admin_email, settings.admin_password)
    if settings.seed_kb_dir:
        async with app.state.pool.connection() as conn:
            empty = (await (await conn.execute("SELECT count(*) AS n FROM documents")).fetchone())[
                "n"
            ] == 0
        if empty:
            results = await ingest_folder(
                app.state.pool,
                app.state.llm,
                settings.seed_kb_dir,
                max_chars=settings.chunk_max_chars,
                overlap=settings.chunk_overlap_chars,
            )
            log.info("seeded %d documents from %s", len(results), settings.seed_kb_dir)
    yield
    await app.state.pool.close()


app = FastAPI(title="Assistant téléconseillers (RAG)", version="1.0.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=get_settings().cors_origins,
    allow_methods=["*"],
    allow_headers=["Authorization", "Content-Type"],
)
app.include_router(auth.router)
app.include_router(documents.router)
app.include_router(ask.router)


@app.get("/api/health")
async def health() -> dict:
    return {"status": "ok"}
