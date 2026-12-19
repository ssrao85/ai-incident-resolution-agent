"""Knowledge base endpoints: list, details, upload, search, re-index."""
from __future__ import annotations

import json
import re
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import cfg, get_settings
from app.database import get_db
from app.models import Incident, KnowledgeChunk, KnowledgeDocument
from app.rag.ingest import index_uploaded, reindex_all
from app.rag.loader import ALLOWED_UPLOAD_EXTENSIONS, SOURCE_TYPES, load_uploaded_file
from app.rag.retriever import get_retriever
from app.schemas import (IncidentOut, KnowledgeDocumentDetail, KnowledgeDocumentOut, KnowledgeSearchRequest,
                         KnowledgeSearchResponse, ReindexResponse, SearchHit)
from app.services.audit import audit
from app.services.security import sanitize_filename

router = APIRouter(prefix="/api/knowledge", tags=["knowledge"])


@router.get("", response_model=list[KnowledgeDocumentOut], summary="List knowledge documents")
def list_documents(source_type: str | None = None, q: str | None = None, db: Session = Depends(get_db)):
    stmt = select(KnowledgeDocument).order_by(KnowledgeDocument.source_type, KnowledgeDocument.id)
    if source_type:
        stmt = stmt.where(KnowledgeDocument.source_type == source_type)
    rows = db.execute(stmt).scalars().all()
    if q:
        ql = q.lower()
        rows = [r for r in rows if ql in r.title.lower() or ql in r.id.lower() or ql in (r.application or "").lower()]
    return [KnowledgeDocumentOut.model_validate(r) for r in rows]


@router.get("/source-types", response_model=list[str])
def source_types():
    return SOURCE_TYPES


@router.post("/search", response_model=KnowledgeSearchResponse, summary="Hybrid semantic + keyword search with relevance filtering")
def search(body: KnowledgeSearchRequest):
    res = get_retriever().search(body.query, top_k=body.top_k, source_types=body.source_types,
                                 include_below_threshold=body.include_below_threshold)
    return KnowledgeSearchResponse(query=body.query, mode=res.mode, threshold=res.threshold,
                                   hits=[SearchHit(**h.to_dict()) for h in res.hits], filtered_out=res.filtered_out)


@router.post("/reindex", response_model=ReindexResponse, summary="Rebuild chunks and vectors for all documents")
def reindex(db: Session = Depends(get_db)):
    result = reindex_all(db)
    audit(db, "user", "knowledge.reindex", "knowledge", "all", {"chunks": result["chunks"]})
    db.commit()
    return ReindexResponse(**result)


def _validate_upload(name: str, data: bytes) -> str:
    ext = Path(name).suffix.lower()
    if ext not in ALLOWED_UPLOAD_EXTENSIONS:
        raise HTTPException(415, f"Unsupported file type '{ext}'. Allowed: {', '.join(sorted(ALLOWED_UPLOAD_EXTENSIONS))}")
    max_bytes = get_settings().upload_max_mb * 1024 * 1024
    if len(data) > max_bytes:
        raise HTTPException(413, f"File exceeds {get_settings().upload_max_mb} MB limit")
    if len(data) < 20:
        raise HTTPException(422, "File is empty or too small")
    if ext == ".pdf":
        if not data.startswith(b"%PDF-"):
            raise HTTPException(422, "File content is not a valid PDF")
    else:
        if b"\x00" in data:
            raise HTTPException(422, "Binary content is not allowed in text documents")
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            raise HTTPException(422, "Text documents must be UTF-8 encoded")
        if ext == ".json":
            try:
                parsed = json.loads(text)
            except json.JSONDecodeError as exc:
                raise HTTPException(422, f"Invalid JSON: {exc}")
            records = parsed.get("incidents") if isinstance(parsed, dict) else parsed
            if not isinstance(records, list) or not records:
                raise HTTPException(422, "JSON uploads must contain a list of incident records (or {'incidents': [...]})")
            for r in records:
                if not isinstance(r, dict) or not re.fullmatch(r"INC-\d{4,}", str(r.get("incident_id", ""))) or not r.get("title"):
                    raise HTTPException(422, "Each incident record needs incident_id (INC-NNNN) and title")
    return ext


@router.post("/upload", response_model=list[KnowledgeDocumentOut], status_code=201, summary="Upload and index a document")
async def upload(file: UploadFile = File(...), title: str | None = Form(None, max_length=300),
                 source_type: str = Form("runbook"), category: str = Form("general", max_length=40),
                 application: str = Form("All", max_length=120), db: Session = Depends(get_db)):
    if source_type not in SOURCE_TYPES:
        raise HTTPException(422, f"source_type must be one of {SOURCE_TYPES}")
    data = await file.read(get_settings().upload_max_mb * 1024 * 1024 + 1)
    original = file.filename or "upload.txt"
    ext = _validate_upload(original, data)

    existing = [r for r in db.execute(select(KnowledgeDocument.id)).scalars().all() if r.startswith("UPL-")]
    n = max([0, *[int(x[4:]) for x in existing if x[4:].isdigit()]]) + 1
    doc_id = f"UPL-{n:03d}"
    upload_dir = get_settings().upload_dir
    upload_dir.mkdir(parents=True, exist_ok=True)
    path = upload_dir / f"{doc_id}_{sanitize_filename(original)}"
    path.write_bytes(data)
    try:
        docs = load_uploaded_file(path, doc_id, {"title": title, "source_type": source_type, "category": category,
                                                 "application": application})
    except Exception as exc:  # noqa: BLE001
        path.unlink(missing_ok=True)
        raise HTTPException(422, f"Could not extract text: {exc}")
    for d in docs:
        row = db.get(KnowledgeDocument, d.doc_id)
        if row is not None and row.origin != "upload":
            path.unlink(missing_ok=True)
            raise HTTPException(409, f"Document id {d.doc_id} already exists in the sample knowledge base")
        if ext == ".json":
            d.is_synthetic = False
    index_uploaded(db, docs)
    audit(db, "user", "knowledge.upload", "knowledge", ",".join(d.doc_id for d in docs), {"filename": path.name})
    db.commit()
    return [KnowledgeDocumentOut.model_validate(db.get(KnowledgeDocument, d.doc_id)) for d in docs]


@router.get("/{doc_id}", response_model=KnowledgeDocumentDetail, summary="Document details, chunks and related incidents")
def get_document(doc_id: str, db: Session = Depends(get_db)):
    doc = db.get(KnowledgeDocument, doc_id)
    if doc is None:
        raise HTTPException(404, f"Document {doc_id} not found")
    chunks = db.execute(select(KnowledgeChunk).where(KnowledgeChunk.doc_id == doc_id).order_by(KnowledgeChunk.chunk_index)).scalars().all()
    related_ids = list(dict.fromkeys(doc.related_incidents or []))
    # incidents whose record lists this document, plus incidents sharing an error code
    related = [i for i in (db.get(Incident, x) for x in related_ids) if i is not None]
    if doc.error_codes:
        for inc in db.execute(select(Incident)).scalars().all():
            if inc not in related and set(inc.error_codes or []) & set(doc.error_codes):
                related.append(inc)
    content = "\n\n".join(c.text.split("\n", 1)[-1] if c.chunk_index else c.text for c in chunks)
    return KnowledgeDocumentDetail(
        **KnowledgeDocumentOut.model_validate(doc).model_dump(), content=content,
        chunks=[{"id": c.id, "index": c.chunk_index, "section": c.meta.get("section"), "text": c.text,
                 "chars": len(c.text)} for c in chunks],
        related_incident_records=[IncidentOut.model_validate(i) for i in related[:20]])


@router.delete("/{doc_id}", status_code=204, summary="Delete an uploaded document (sample documents cannot be deleted)")
def delete_document(doc_id: str, db: Session = Depends(get_db)):
    doc = db.get(KnowledgeDocument, doc_id)
    if doc is None:
        raise HTTPException(404, f"Document {doc_id} not found")
    if doc.origin != "upload":
        raise HTTPException(403, "Sample documents cannot be deleted")
    from app.rag.vectorstore import get_store

    get_store().delete_document(cfg("embedding_model"), doc_id)
    others = db.execute(select(KnowledgeDocument).where(KnowledgeDocument.file_path == doc.file_path,
                                                        KnowledgeDocument.id != doc_id)).scalars().all()
    if not others:
        Path(doc.file_path).unlink(missing_ok=True)
    db.delete(doc)
    audit(db, "user", "knowledge.delete", "knowledge", doc_id)
    db.commit()
    get_retriever().invalidate()
