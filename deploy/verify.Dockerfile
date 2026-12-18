# Judge's replay image: the same check as `make verify`, without uv or Python on the host.
# Build from the repository root:  docker compose run --rm verify   (compose.yaml)
# Only what the replay reads is copied; no key, state or secret enters the image, and the container runs without network.
FROM python:3.12-slim

COPY --from=ghcr.io/astral-sh/uv:0.12.5 /uv /usr/local/bin/uv

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/app/.venv \
    PATH=/app/.venv/bin:$PATH

WORKDIR /app
COPY pyproject.toml uv.lock README.md README.ms.md ./
RUN uv sync --frozen --no-dev --no-install-project

COPY engine/ engine/
COPY domains/ domains/
COPY api/ api/
COPY config/ config/
COPY scripts/ scripts/
COPY replay/ replay/
COPY docs/ docs/
COPY web/ web/

RUN useradd --system --uid 10001 --home /app vouch
USER vouch

CMD ["python", "-m", "scripts.verify"]
