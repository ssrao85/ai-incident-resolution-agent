"""Step 4: structure-aware chunking.

Strategy (see docs/rag_design.md for the rationale):
1. Historical incident records are kept as ONE chunk each. Symptoms, root cause and
   resolution must stay together, otherwise retrieval returns a root cause without the
   symptoms that justify it.
2. Markdown documents are first split on headings (#, ##, ###) so that a chunk never mixes
   e.g. "Symptoms" with "Resolution Guidance".
3. Sections longer than ``chunk_size`` characters are split with a recursive splitter that
   prefers paragraph, then line, then sentence boundaries, with ``chunk_overlap`` characters
   of overlap so a numbered procedure step cut at a boundary keeps its context.
4. Each chunk is prefixed with a breadcrumb "Document title > Section" so that the chunk is
   self-describing for both the embedding model and the LLM.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from langchain_text_splitters import MarkdownHeaderTextSplitter, RecursiveCharacterTextSplitter

from app.rag.loader import LoadedDocument

HEADERS = [("#", "h1"), ("##", "h2"), ("###", "h3")]


@dataclass
class Chunk:
    chunk_id: str
    doc_id: str
    index: int
    text: str
    metadata: dict[str, Any]


def _base_metadata(doc: LoadedDocument) -> dict[str, Any]:
    md: dict[str, Any] = {
        "doc_id": doc.doc_id,
        "title": doc.title,
        "source_type": doc.source_type,
        "category": doc.category,
        "application": doc.application,
        "incident_id": doc.incident_id or "",
        "related_incidents": ",".join(doc.related_incidents),
        "error_codes": ",".join(doc.error_codes),
        "is_synthetic": bool(doc.is_synthetic),
        "origin": doc.origin,
    }
    for k, v in doc.extra.items():
        md[k] = str(v)
    return md


def chunk_document(doc: LoadedDocument, chunk_size: int = 1000, chunk_overlap: int = 150) -> list[Chunk]:
    if chunk_overlap >= chunk_size:
        raise ValueError("chunk_overlap must be smaller than chunk_size")
    base = _base_metadata(doc)
    recursive = RecursiveCharacterTextSplitter(
        chunk_size=chunk_size,
        chunk_overlap=chunk_overlap,
        separators=["\n\n", "\n", ". ", " ", ""],
        keep_separator=False,
    )

    pieces: list[tuple[str, str]] = []  # (section, text)
    if doc.source_type == "historical_incident" and len(doc.text) <= chunk_size * 2:
        pieces.append(("Incident record", doc.text))
    elif "\n#" in "\n" + doc.text:
        splitter = MarkdownHeaderTextSplitter(headers_to_split_on=HEADERS, strip_headers=True)
        for section_doc in splitter.split_text(doc.text):
            # The document title (h1) is already in the breadcrumb prefix, so only h2/h3 form the section.
            path = [section_doc.metadata.get(h) for h in ("h2", "h3") if section_doc.metadata.get(h)]
            section = " > ".join(path) or "Overview"
            content = section_doc.page_content.strip()
            if not content:
                continue
            for part in recursive.split_text(content):
                pieces.append((section, part))
    else:
        for part in recursive.split_text(doc.text):
            pieces.append(("Body", part))

    chunks = []
    for i, (section, text) in enumerate(pieces):
        prefix = f"{doc.title} > {section}" if section not in ("Incident record",) else doc.title
        chunks.append(
            Chunk(
                chunk_id=f"{doc.doc_id}::{i}",
                doc_id=doc.doc_id,
                index=i,
                text=f"{prefix}\n{text.strip()}",
                metadata={**base, "section": section, "chunk_index": i},
            )
        )
    return chunks
