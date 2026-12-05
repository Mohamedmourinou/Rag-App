"""Grounded answer generation: numbered sources in, cited answer out."""

from __future__ import annotations

import re
from dataclasses import dataclass

from app.rag.retrieval import RetrievedChunk

NOT_FOUND = (
    "Je ne trouve pas cette information dans la base de connaissances. "
    "Ne répondez pas de mémoire : proposez un rappel au client ou transférez à un superviseur."
)

SYSTEM_PROMPT = f"""Tu es l'assistant interne des téléconseillers de Lumio Télécom.
Un conseiller est en ligne avec un client et te pose une question. Réponds-lui
uniquement à partir des sources numérotées fournies.

Règles :
- Chaque information (prix, délai, montant, condition, étape) doit être suivie du numéro
  de sa source entre crochets, par exemple [2]. N'utilise que les numéros fournis.
- Ne donne jamais un chiffre, un délai ou une règle qui n'est pas dans les sources.
- Si les sources ne permettent pas de répondre à la question, réponds exactement :
  « {NOT_FOUND} »
  Si elles ne répondent qu'à une partie, réponds à cette partie et précise ce qui manque.
- Sois bref et directement utilisable pendant l'appel : 1 à 5 phrases, ou des étapes
  numérotées pour une procédure. Pas d'introduction ni de formule de politesse.
- Réponds en français."""


@dataclass
class ParsedAnswer:
    text: str
    answerable: bool
    cited: list[int]  # 1-based source numbers actually cited


def build_user_prompt(question: str, chunks: list[RetrievedChunk]) -> str:
    blocks = []
    for n, chunk in enumerate(chunks, start=1):
        header = f"{chunk.title} - {chunk.heading}" if chunk.heading else chunk.title
        blocks.append(f"[{n}] {header}\n{chunk.content}")
    sources = "\n\n".join(blocks) if blocks else "(aucune source)"
    return f"Sources :\n\n{sources}\n\nQuestion du conseiller : {question}"


_CITATION = re.compile(r"\[(\d+(?:\s*[,;]\s*\d+)*)\]")


def parse_answer(text: str, n_sources: int) -> ParsedAnswer:
    text = text.strip()
    answerable = not text.lstrip('«" ').startswith("Je ne trouve pas cette information")
    cited: set[int] = set()
    for group in _CITATION.findall(text):
        for number in re.split(r"\s*[,;]\s*", group):
            n = int(number)
            if 1 <= n <= n_sources:  # ignore hallucinated source numbers
                cited.add(n)
    return ParsedAnswer(text=text, answerable=answerable, cited=sorted(cited))
