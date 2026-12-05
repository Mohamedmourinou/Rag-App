"""The API end to end, on a real PostgreSQL (pgvector) with the offline fake LLM."""

from __future__ import annotations

import os
from pathlib import Path

import psycopg
import pytest

ADMIN = {"email": "chef@test.example", "password": "superviseur-test"}
KB = Path(__file__).resolve().parents[2] / "kb"
ADMIN_DSN = os.environ.get("TEST_DATABASE_ADMIN_URL", "postgresql://rag:rag@localhost:5434/rag")
TEST_DB = "rag_test"


def _database_available() -> bool:
    try:
        psycopg.connect(ADMIN_DSN, connect_timeout=3).close()
        return True
    except psycopg.OperationalError:
        return False


pytestmark = [
    pytest.mark.db,
    pytest.mark.skipif(not _database_available(), reason="PostgreSQL not reachable"),
]


@pytest.fixture(scope="module")
def client():
    with psycopg.connect(ADMIN_DSN, autocommit=True) as conn:
        conn.execute(f"DROP DATABASE IF EXISTS {TEST_DB} WITH (FORCE)")
        conn.execute(f"CREATE DATABASE {TEST_DB}")
    env = {
        "DATABASE_URL": ADMIN_DSN.rsplit("/", 1)[0] + f"/{TEST_DB}",
        "LLM_PROVIDER": "fake",
        "EMBEDDING_DIM": "256",
        "ADMIN_EMAIL": ADMIN["email"],
        "ADMIN_PASSWORD": ADMIN["password"],
        "SEED_KB_DIR": str(KB),
        "JWT_SECRET": "test-secret-for-the-api-tests-0123456789",
        "RERANK_MIN_SCORE": "0.3",
    }
    old = {k: os.environ.get(k) for k in env}
    os.environ.update(env)
    from app.config import get_settings

    get_settings.cache_clear()
    from fastapi.testclient import TestClient

    from app.main import app

    with TestClient(app) as test_client:
        yield test_client
    for key, value in old.items():
        if value is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = value
    get_settings.cache_clear()


def _login(client, creds) -> dict:
    resp = client.post("/api/auth/login", json=creds)
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.json()['token']}"}


@pytest.fixture(scope="module")
def admin(client):
    return _login(client, ADMIN)


@pytest.fixture(scope="module")
def agent(client, admin):
    creds = {"email": "agent@test.example", "password": "agent-password"}
    resp = client.post("/api/auth/users", json=creds, headers=admin)
    assert resp.status_code == 201, resp.text
    return _login(client, creds)


def test_requires_authentication(client):
    assert client.post("/api/ask", json={"question": "Délai ?"}).status_code == 401
    assert client.get("/api/documents", headers={"Authorization": "Bearer nope"}).status_code == 401


def test_wrong_password_is_rejected(client):
    resp = client.post("/api/auth/login", json={**ADMIN, "password": "mauvais-mdp"})
    assert resp.status_code == 401


def test_knowledge_base_is_seeded(client, agent):
    docs = client.get("/api/documents", headers=agent).json()
    assert len(docs) == len(list(KB.glob("*.md")))
    assert all(d["n_chunks"] > 0 for d in docs)


def test_agents_cannot_manage_documents_or_users(client, agent):
    files = {"file": ("note.md", b"# Note\n\nTexte.", "text/markdown")}
    assert client.post("/api/documents", files=files, headers=agent).status_code == 403
    assert client.get("/api/stats", headers=agent).status_code == 403
    new_user = {"email": "x@test.example", "password": "password-x"}
    assert client.post("/api/auth/users", json=new_user, headers=agent).status_code == 403


def test_ask_returns_a_cited_answer_with_its_sources(client, agent):
    resp = client.post(
        "/api/ask",
        json={"question": "Quel est le délai d'intervention d'un technicien ?"},
        headers=agent,
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["answerable"]
    assert body["sources"] and body["sources"][0]["n"] == 1
    assert any(s["cited"] for s in body["sources"])
    assert "Intervention" in body["sources"][0]["title"]
    assert body["timings_ms"]["total"] >= 0


def test_unknown_topic_is_not_answered(client, agent):
    resp = client.post("/api/ask", json={"question": "zorglub quantique xylophone"}, headers=agent)
    body = resp.json()
    assert not body["answerable"] and body["sources"] == []
    assert "superviseur" in body["answer"]


def test_upload_replace_and_delete_a_document(client, admin, agent):
    files = {"file": ("note-interne.md", b"# Note interne\n\n## Code\nLe code wifi est 1234.")}
    created = client.post("/api/documents", files=files, headers=admin).json()
    assert created["status"] == "created" and created["n_chunks"] == 1

    again = client.post("/api/documents", files=files, headers=admin).json()
    assert again["status"] == "unchanged"

    files = {"file": ("note-interne.md", b"# Note interne\n\n## Code\nLe code est 5678.")}
    updated = client.post("/api/documents", files=files, headers=admin).json()
    assert updated["status"] == "updated" and updated["document_id"] == created["document_id"]

    chunks = client.get(f"/api/documents/{created['document_id']}/chunks", headers=agent).json()
    assert "5678" in chunks[0]["content"]

    resp = client.delete(f"/api/documents/{created['document_id']}", headers=admin)
    assert resp.status_code == 204
    assert (
        client.delete(f"/api/documents/{created['document_id']}", headers=admin).status_code == 404
    )


def test_unsupported_file_is_rejected(client, admin):
    files = {"file": ("photo.png", b"\x89PNG")}
    resp = client.post("/api/documents", files=files, headers=admin)
    assert resp.status_code == 400


def test_stats_list_unanswered_questions(client, admin, agent):
    client.post("/api/ask", json={"question": "zorglub quantique xylophone"}, headers=agent)
    stats = client.get("/api/stats", headers=admin).json()
    assert stats["questions"] >= 1 and stats["unanswered"] >= 1
    assert any("zorglub" in q["question"] for q in stats["unanswered_questions"])
