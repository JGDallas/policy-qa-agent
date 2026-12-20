FROM python:3.12-slim

COPY --from=ghcr.io/astral-sh/uv:0.13.9 /uv /bin/uv

WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    PATH="/app/.venv/bin:$PATH"

# Dependencies first, so this layer is reused until pyproject.toml or uv.lock changes.
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project

COPY README.md ./
COPY src ./src
RUN uv sync --locked --no-dev

# Bake the embedding model into the image so the running container needs no network.
# The cache sits outside /app so the compose bind mounts cannot hide it.
ENV EMBEDDING_CACHE_DIR=/opt/models/fastembed
RUN python -c "from policyqa.ingest.embed import get_embedder; get_embedder().embed_query('warm up')" \
    && chmod -R a+rX /opt/models

RUN useradd --create-home appuser && mkdir -p /app/data && chown appuser /app/data
USER appuser

# The re-ranker model is not baked in: the chosen retrieval mode (vector+rewrite) does not use it.
EXPOSE 8000
CMD ["uvicorn", "policyqa.api:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000"]
