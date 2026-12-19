"""FastAPI application entry point.

Run from backend/:  uvicorn app.main:app --reload --port 8000
API docs:            http://localhost:8000/docs
"""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api import approvals, chat, incidents, investigations, knowledge, system
from app.config import get_settings
from app.database import SessionLocal, init_db

settings = get_settings()
logging.basicConfig(level=settings.log_level, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)
logger = logging.getLogger("app")


def startup() -> None:
    from app.rag.ingest import ensure_index
    from app.services.seed import seed_incidents
    from app.services.settings_service import load_overrides

    for d in (settings.data_dir, settings.chroma_dir, settings.upload_dir):
        d.mkdir(parents=True, exist_ok=True)
    init_db()
    db = SessionLocal()
    try:
        load_overrides(db)
        if settings.seed_on_startup:
            seed_incidents(db)
        if settings.ingest_on_startup:
            result = ensure_index(db)
            if result:
                logger.info("initial knowledge index: %s", result)
    finally:
        db.close()


@asynccontextmanager
async def lifespan(_: FastAPI):
    startup()
    yield


app = FastAPI(
    title=settings.app_name,
    version="1.0.0",
    description="AI-powered IT incident investigation with RAG (ChromaDB + Ollama), a LangGraph workflow and "
                "human-in-the-loop approval. Remediation is simulated only.",
    lifespan=lifespan,
)
app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origin_list, allow_credentials=False,
                   allow_methods=["*"], allow_headers=["*"])


@app.exception_handler(RequestValidationError)
async def validation_handler(_: Request, exc: RequestValidationError):
    errors = [{"field": ".".join(str(p) for p in e["loc"] if p != "body"), "message": e["msg"]} for e in exc.errors()]
    return JSONResponse(status_code=422, content={"detail": "Validation failed", "errors": errors})


@app.exception_handler(Exception)
async def unhandled_handler(_: Request, exc: Exception):
    logger.exception("unhandled error")
    return JSONResponse(status_code=500, content={"detail": f"Internal error ({type(exc).__name__}). See server logs."})


for r in (system.router, chat.router, incidents.router, investigations.router, knowledge.router, approvals.router):
    app.include_router(r)


@app.get("/", include_in_schema=False)
def root():
    """The API has no UI of its own; point browsers at the React app and the API docs."""
    return {
        "service": settings.app_name,
        "message": "This is the backend API. Open the React UI in your browser instead.",
        "ui": "http://localhost:5174 (or 5173 if that port is free)",
        "api_docs": "/docs",
        "health": "/health",
    }
