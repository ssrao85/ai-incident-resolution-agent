"""Step 1-3 of the RAG pipeline: load documents, extract text, clean and normalise it.

Supported inputs
* Markdown runbooks / procedures / guides with a simple ``key: value`` front-matter block.
* Historical incident records (JSON). Each incident becomes one document.
* Uploaded .md, .txt, .pdf and .json files.
"""
from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from app.services.security import redact_sensitive

SOURCE_TYPES = [
    "runbook",
    "historical_incident",
    "resolution_procedure",
    "application_guide",
    "infrastructure_guide",
    "vendor_reference",
    "other",
]

ALLOWED_UPLOAD_EXTENSIONS = {".md", ".markdown", ".txt", ".pdf", ".json"}


@dataclass
class LoadedDocument:
    doc_id: str
    title: str
    text: str
    source_type: str
    file_path: str
    filename: str
    category: str = "general"
    application: str = "All"
    incident_id: str | None = None
    related_incidents: list[str] = field(default_factory=list)
    error_codes: list[str] = field(default_factory=list)
    origin: str = "sample"
    is_synthetic: bool = True
    extra: dict[str, Any] = field(default_factory=dict)


# ----------------------------------------------------------------- cleaning
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_SYNTHETIC_NOTICE = re.compile(r"^>\s*SYNTHETIC DEMONSTRATION DATA.*$", re.M)


def clean_text(text: str) -> str:
    """Normalise unicode, strip control characters and boilerplate, tidy whitespace.

    Newlines are preserved because the chunker relies on paragraph and list structure.
    """
    text = unicodedata.normalize("NFKC", text)
    # Credentials pasted into documents must never be indexed or sent to the LLM.
    text = redact_sensitive(text)
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\t", "    ")
    text = _CONTROL.sub("", text)
    text = _SYNTHETIC_NOTICE.sub("", text)  # tracked in metadata instead (is_synthetic)
    text = re.sub(r"[ \u00a0]+\n", "\n", text)
    text = re.sub(r"(?<=\S)[ ]{2,}(?=\S)", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _split_list(value: str | None) -> list[str]:
    if not value:
        return []
    return [v.strip() for v in value.split(",") if v.strip()]


def parse_front_matter(raw: str) -> tuple[dict[str, str], str]:
    if not raw.startswith("---"):
        return {}, raw
    end = raw.find("\n---", 3)
    if end == -1:
        return {}, raw
    meta: dict[str, str] = {}
    for line in raw[3:end].strip().splitlines():
        if ":" in line:
            k, v = line.split(":", 1)
            meta[k.strip().lower()] = v.strip()
    return meta, raw[end + 4 :]


def _first_heading(text: str) -> str | None:
    m = re.search(r"^#\s+(.+)$", text, re.M)
    return m.group(1).strip() if m else None


# ---------------------------------------------------------------- loaders
def load_markdown(path: Path, origin: str = "sample", overrides: dict[str, Any] | None = None) -> LoadedDocument:
    raw = path.read_text(encoding="utf-8")
    meta, body = parse_front_matter(raw)
    overrides = {k: v for k, v in (overrides or {}).items() if v}
    is_synthetic = "SYNTHETIC DEMONSTRATION DATA" in raw
    doc_id = overrides.get("doc_id") or meta.get("doc_id") or path.stem
    return LoadedDocument(
        doc_id=doc_id,
        title=overrides.get("title") or meta.get("title") or _first_heading(body) or path.stem,
        text=clean_text(body),
        source_type=overrides.get("source_type") or meta.get("source_type", "other"),
        category=overrides.get("category") or meta.get("category", "general"),
        application=overrides.get("application") or meta.get("application", "All"),
        related_incidents=_split_list(meta.get("related_incidents")),
        error_codes=_split_list(meta.get("error_codes")),
        file_path=str(path),
        filename=path.name,
        origin=origin,
        is_synthetic=is_synthetic,
        extra={"risk_level": meta["risk_level"]} if "risk_level" in meta else {},
    )


def incident_to_text(inc: dict[str, Any]) -> str:
    symptoms = "\n".join(f"- {s}" for s in inc.get("symptoms", []))
    codes = ", ".join(inc.get("error_codes", [])) or "none recorded"
    return clean_text(
        f"# Historical Incident {inc['incident_id']}: {inc['title']}\n\n"
        f"Application: {inc.get('application', 'Unknown')}\n"
        f"Environment: {inc.get('environment', 'Production')}\n"
        f"Severity: {inc.get('severity', 'Unknown')}\n"
        f"Category: {inc.get('category', 'Other')}\n"
        f"Error codes: {codes}\n"
        f"Date: {inc.get('created_at', 'unknown')}\n\n"
        f"## Description\n{inc.get('description', '')}\n\n"
        f"## Symptoms\n{symptoms}\n\n"
        f"## Root Cause\n{inc.get('root_cause', 'Not recorded')}\n\n"
        f"## Resolution\n{inc.get('resolution', 'Not recorded')}\n"
    )


def load_incident_records(path: Path, origin: str = "sample") -> list[LoadedDocument]:
    data = json.loads(path.read_text(encoding="utf-8"))
    records = data["incidents"] if isinstance(data, dict) else data
    is_synthetic = isinstance(data, dict) and "SYNTHETIC" in str(data.get("_notice", ""))
    docs = []
    for inc in records:
        if not inc.get("incident_id") or not inc.get("title"):
            raise ValueError("Each incident record needs incident_id and title")
        docs.append(
            LoadedDocument(
                doc_id=inc["incident_id"],
                title=f"{inc['incident_id']}: {inc['title']}",
                text=incident_to_text(inc),
                source_type="historical_incident",
                category=str(inc.get("category", "Other")).lower(),
                application=inc.get("application", "Unknown"),
                incident_id=inc["incident_id"],
                related_incidents=[inc["incident_id"]],
                error_codes=list(inc.get("error_codes", [])),
                file_path=str(path),
                filename=path.name,
                origin=origin,
                is_synthetic=is_synthetic,
                extra={
                    "root_cause_category": inc.get("root_cause_category", ""),
                    "severity": inc.get("severity", ""),
                },
            )
        )
    return docs


def load_pdf_text(path: Path) -> str:
    from pypdf import PdfReader

    reader = PdfReader(str(path))
    return "\n\n".join((page.extract_text() or "") for page in reader.pages)


def load_uploaded_file(path: Path, doc_id: str, meta: dict[str, Any]) -> list[LoadedDocument]:
    ext = path.suffix.lower()
    if ext not in ALLOWED_UPLOAD_EXTENSIONS:
        raise ValueError(f"Unsupported file type {ext}")
    if ext == ".json":
        return load_incident_records(path, origin="upload")
    if ext in {".md", ".markdown"}:
        return [load_markdown(path, origin="upload", overrides={**meta, "doc_id": doc_id})]
    raw = load_pdf_text(path) if ext == ".pdf" else path.read_text(encoding="utf-8")
    text = clean_text(raw)
    if len(text) < 20:
        raise ValueError("No extractable text found in the document")
    return [
        LoadedDocument(
            doc_id=doc_id,
            title=meta.get("title") or path.stem,
            text=text,
            source_type=meta.get("source_type") or "other",
            category=meta.get("category") or "general",
            application=meta.get("application") or "All",
            file_path=str(path),
            filename=path.name,
            origin="upload",
            is_synthetic=False,
        )
    ]


def discover_sample_documents(sample_dir: Path) -> list[LoadedDocument]:
    docs: list[LoadedDocument] = []
    for sub in ("runbooks", "resolutions", "app_docs"):
        for path in sorted((sample_dir / sub).glob("*.md")):
            docs.append(load_markdown(path))
    for path in sorted((sample_dir / "historical_incidents").glob("*.json")):
        docs.extend(load_incident_records(path))
    return docs
