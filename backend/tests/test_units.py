"""Pure functions: chunking, fusion, answer parsing, security, fake LLM."""

from __future__ import annotations

import time

from app.llm import FakeLLM, tokens
from app.rag.chunking import chunk_document, document_title, embedding_text, extract_text
from app.rag.generation import NOT_FOUND, build_user_prompt, parse_answer
from app.rag.ingest import slugify
from app.rag.retrieval import RetrievedChunk, reciprocal_rank_fusion
from app.security import create_token, decode_token, hash_password, verify_password

SECRET = "unit-test-secret-of-at-least-32-bytes!"

DOC = """# Intervention d'un technicien

Catégorie : Assistance technique

## Délais
- Fibre : 48 heures ouvrées.
- Cuivre : 72 heures ouvrées.

## Frais
Forfait de déplacement de 79 €.
"""


def test_chunks_follow_sections_and_keep_their_heading():
    title = document_title(DOC, "intervention-technicien.md")
    chunks = chunk_document(DOC, title)
    assert title == "Intervention d'un technicien"
    assert [c.heading for c in chunks] == ["", "Délais", "Frais"]
    assert "72 heures" in chunks[1].content
    assert embedding_text(title, chunks[1]).startswith("Intervention d'un technicien - Délais\n")


def test_long_sections_are_split_on_paragraphs_with_overlap():
    body = "\n\n".join(f"Paragraphe {i} " + "mot " * 60 for i in range(10))
    chunks = chunk_document(f"# T\n\n## Long\n{body}", "T", max_chars=600, overlap=100)
    assert len(chunks) > 3
    assert all(len(c.content) <= 600 + 100 + 2 for c in chunks)
    assert all(c.heading == "Long" for c in chunks)
    assert [c.ord for c in chunks] == list(range(len(chunks)))


def test_title_falls_back_to_filename():
    assert document_title("pas de titre", "mon-fichier.txt") == "Mon fichier"


def test_extract_text_rejects_unknown_formats():
    assert extract_text("a.md", "é".encode()) == "é"
    try:
        extract_text("a.docx", b"x")
    except ValueError as exc:
        assert ".docx" in str(exc)
    else:
        raise AssertionError("expected ValueError")


def test_slugify():
    assert slugify("Résiliation Motif Légitime.md") == "resiliation-motif-legitime"


def _chunk(i: int) -> RetrievedChunk:
    return RetrievedChunk(i, 1, "s", "T", "", f"c{i}", f"c{i}")


def test_rrf_rewards_chunks_found_by_both_retrievers():
    vector = [_chunk(1), _chunk(2), _chunk(3)]
    keyword = [_chunk(3), _chunk(4)]
    fused = reciprocal_rank_fusion(vector, keyword)
    assert fused[0].id == 3  # rank 3 + rank 1 beats rank 1 alone
    assert {c.id for c in fused} == {1, 2, 3, 4}
    assert fused[0].scores["rrf"] == 1 / 63 + 1 / 61


def test_parse_answer_keeps_valid_citations_only():
    parsed = parse_answer("Délai de 48 h [1]. Frais de 79 € [2, 3]. Faux [9].", n_sources=3)
    assert parsed.answerable and parsed.cited == [1, 2, 3]


def test_parse_answer_detects_abstention():
    assert not parse_answer(NOT_FOUND, 3).answerable
    assert not parse_answer(f"« {NOT_FOUND} »", 3).answerable


def test_prompt_numbers_sources():
    prompt = build_user_prompt("Délai ?", [_chunk(7), _chunk(8)])
    assert "[1] T\nc7" in prompt and "[2] T\nc8" in prompt
    assert prompt.endswith("Question du conseiller : Délai ?")


def test_password_hashing():
    h = hash_password("motdepasse")
    assert verify_password("motdepasse", h)
    assert not verify_password("autre", h)
    assert not verify_password("x", "not-a-hash")


def test_token_roundtrip_and_expiry():
    token = create_token(42, "agent", SECRET, hours=1)
    assert decode_token(token, SECRET)["sub"] == "42"
    assert decode_token(token, SECRET[::-1]) is None
    expired = create_token(42, "agent", SECRET, hours=-1)
    time.sleep(0.01)
    assert decode_token(expired, SECRET) is None


def test_tokens_ignore_accents_and_stopwords():
    assert tokens("Le délai de résiliation") == ["delai", "resiliation"]


async def test_fake_llm_ranks_overlapping_documents_first():
    llm = FakeLLM(64)
    scores = await llm.rerank("délai technicien fibre", ["prix du forfait", "délai du technicien"])
    assert scores[1] > scores[0]
    vectors = await llm.embed(["délai technicien"], "query")
    assert len(vectors[0]) == 64
