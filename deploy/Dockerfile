# Vouch service image. Build from the repository root:  docker build -f deploy/Dockerfile -t aih26:<tag> .
# Only the folders the service needs are copied; state, secrets and tests never enter the image.
FROM python:3.12-slim

COPY --from=ghcr.io/astral-sh/uv:0.12.5 /uv /usr/local/bin/uv

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/app/.venv \
    PATH=/app/.venv/bin:$PATH

WORKDIR /app
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --frozen --no-dev --no-install-project

COPY engine/ engine/
COPY domains/ domains/
COPY api/ api/
COPY config/ config/
COPY web/ web/

RUN useradd --system --uid 10001 --home /app vouch && mkdir -p /app/state && chown vouch /app/state
USER vouch

EXPOSE 8080
HEALTHCHECK --interval=120s --timeout=5s --start-period=30s --start-interval=2s --retries=3 \
  CMD ["python", "-c", "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8080/health', timeout=4).status == 200 else 1)"]

CMD ["python", "-m", "api.app"]
