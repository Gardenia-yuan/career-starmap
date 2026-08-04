FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app
RUN python -m pip install uv==0.11.26
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --frozen --no-dev --no-install-project
COPY src ./src
COPY services/rag-job-definition/rag ./services/rag-job-definition/rag
COPY data/dictionaries ./data/dictionaries
COPY data/evaluation/development/manifest.json ./data/evaluation/development/manifest.json
COPY data/manifests ./data/manifests
RUN uv sync --frozen --no-dev

ENV PATH="/app/.venv/bin:$PATH"

RUN useradd --create-home --uid 10001 appuser \
    && mkdir -p /app/data/runtime /data/runtime \
    && chown -R appuser:appuser /app /data/runtime
USER appuser

EXPOSE 8080
CMD ["uvicorn", "src.platform.api:app", "--host", "0.0.0.0", "--port", "8080"]
