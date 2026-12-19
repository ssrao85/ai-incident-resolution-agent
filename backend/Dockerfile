# Backend image: FastAPI + LangGraph agent. Build from the repository root:
#   docker build -f backend/Dockerfile -t incident-agent-api .
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    DATA_DIR=/data \
    OLLAMA_BASE_URL=http://host.docker.internal:11434

WORKDIR /app/backend
COPY backend/requirements.txt ./requirements.txt
RUN pip install --upgrade pip && pip install -r requirements.txt

COPY backend/app ./app
COPY backend/scripts ./scripts
COPY sample_data /app/sample_data

# Run as an unprivileged user; /data holds SQLite, ChromaDB, checkpoints and uploads.
RUN useradd --create-home --uid 10001 agent && mkdir -p /data && chown -R agent /data
USER agent
VOLUME ["/data"]
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=60s --retries=3 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/health').status==200 else 1)"

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
