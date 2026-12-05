"""Split documents into chunks that keep their context.

Markdown is split on headings: each chunk carries the document title and its section
heading, so "Délais : 48 heures ouvrées" stays attached to "Intervention d'un technicien".
Sections longer than `max_chars` are split on paragraph boundaries, with an overlap.
"""

from __future__ import annotations

import io
import re
from dataclasses import dataclass
from pathlib import Path

_HEADING = re.compile(r"^(#{1,3})\s+(.+?)\s*$", re.M)


@dataclass(frozen=True)
class Chunk:
    ord: int
    heading: str
    content: str


def extract_text(filename: str, data: bytes) -> str:
    suffix = Path(filename).suffix.lower()
    if suffix in (".md", ".txt"):
        return data.decode("utf-8", errors="replace")
    if suffix == ".pdf":
        from pypdf import PdfReader

        reader = PdfReader(io.BytesIO(data))
        return "\n\n".join((page.extract_text() or "") for page in reader.pages)
    raise ValueError(f"Unsupported file type: {suffix or filename}")


def document_title(text: str, filename: str) -> str:
    match = re.search(r"^#\s+(.+?)\s*$", text, re.M)
    return match.group(1) if match else Path(filename).stem.replace("-", " ").capitalize()


def _sections(text: str) -> list[tuple[str, str]]:
    """(heading, body) pairs; text before the first sub-heading gets an empty heading."""
    matches = [m for m in _HEADING.finditer(text) if len(m.group(1)) >= 2]
    if not matches:
        return [("", _strip_title(text))]
    sections = [("", _strip_title(text[: matches[0].start()]))]
    for i, m in enumerate(matches):
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        sections.append((m.group(2), text[m.end() : end]))
    return [(h, b.strip()) for h, b in sections if b.strip()]


def _strip_title(text: str) -> str:
    return re.sub(r"^#\s+.+?$", "", text, count=1, flags=re.M)


def _split_long(body: str, max_chars: int, overlap: int) -> list[str]:
    if len(body) <= max_chars:
        return [body]
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", body) if p.strip()]
    pieces: list[str] = []
    current = ""
    for para in paragraphs:
        while len(para) > max_chars:  # a single huge paragraph: hard split
            pieces.append(para[:max_chars])
            para = para[max_chars - overlap :]
        if current and len(current) + len(para) + 2 > max_chars:
            pieces.append(current)
            current = current[-overlap:] + "\n\n" + para if overlap else para
        else:
            current = f"{current}\n\n{para}" if current else para
    if current:
        pieces.append(current)
    return pieces


def chunk_document(text: str, title: str, max_chars: int = 1200, overlap: int = 150) -> list[Chunk]:
    chunks: list[Chunk] = []
    for heading, body in _sections(text):
        for piece in _split_long(body, max_chars, overlap):
            chunks.append(Chunk(ord=len(chunks), heading=heading, content=piece))
    return chunks


def embedding_text(title: str, chunk: Chunk) -> str:
    """What gets embedded: the chunk with its title and heading as context."""
    header = f"{title} - {chunk.heading}" if chunk.heading else title
    return f"{header}\n{chunk.content}"
