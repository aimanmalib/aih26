#!/usr/bin/env bash
# Full check run in CI: locked install, lint, format, type check, tests.
# pytest exits 5 when it collects no tests; that is a failure here, never swallowed.
set -euo pipefail
cd "$(dirname "$0")/.."
uv sync --frozen
uv run --frozen ruff check .
uv run --frozen ruff format --check .
uv run --frozen mypy
uv run --frozen python -m scripts.verify
uv run --frozen pytest -q
