# Vouch (aih26)

An entry for **Agentic AI Hackathon 2026**, organised by Proton Solutions.

**Vouch is an accounts-payable agent that checks before it pays.** It gathers the evidence for a supplier invoice (purchase
order, goods receipt, supplier record, bank-detail history), then pays, holds or asks a person; every payment first passes a rule
checker written in code, and a separate verifier agent re-checks the decision. Design: [docs/DESIGN.md](docs/DESIGN.md).
Every design decision and its reason: [docs/02-DECISIONS.md](docs/02-DECISIONS.md).

## What is built so far

The agent engine in [`engine/`](engine):

- **Agent loop** ([`engine/loop.py`](engine/loop.py)): asks the model, runs the tools it asks for, feeds the results back, and stops
  on a final answer or on a limit (model turns, tool calls, seconds, US dollars). Limits live in
  [`config/agent.toml`](config/agent.toml).
- **Typed tools** ([`engine/tools.py`](engine/tools.py)): each tool declares a Pydantic input model, which becomes its JSON Schema.
  Bad arguments come back to the model as an error it can fix; they never crash the run.
- **Action checker** ([`engine/checker.py`](engine/checker.py)): runs before every tool that changes the world. It can allow, block,
  or hold the action for a person. A held action with nobody to approve it is not run.
- **Tool failure recovery** ([`engine/executor.py`](engine/executor.py)): transient failures are retried with back-off, then the
  tool's named fallback is tried, then the error goes back to the model. Failures can be injected on purpose to show this.
- **Three model providers with automatic failover** ([`engine/model_client.py`](engine/model_client.py)): a rate limit,
  server error, timeout or refusal moves the run to the next provider in `config/agent.toml`, and the switch is written to the trace.
- **Trace** ([`engine/trace.py`](engine/trace.py)): every step records role, kind, tool, input, output, time, cost and error.

Run the checks: `bash scripts/gerbang-ujian.sh` (lint, format, type check, tests; the tests use a scripted model and need no
network or key). One live call per provider: `uv run python -m scripts.smoke_live` with keys set as in
[`.env.example`](.env.example).

## Status

- Problem statement: the official problem statements were not available when the build started, so the project is aligned for
  now to the published domain **06 Safe & Reliable Agentic Systems** (with 03 Intelligent Automation and 05 Domain-Specific
  Agentic Apps). If an official problem statement fits better, it will be quoted here word for word ([DESIGN.md](docs/DESIGN.md) §1).
- Live demo: not deployed yet.
- Test results: none yet. Every number this project reports will come from `docs/TEST-RESULTS.md`.

## Timeline

Timeline: I built a practice project on a different problem from 9 to 11 December, in a separate private repository. None of that code is in this repository. Everything here was written between 18 and 20 December 2026. First commit: fda3307.

## Open-source packages, models and APIs

Models and APIs the product calls (set in [`config/agent.toml`](config/agent.toml), tried in this order):

| Model / API | Used for |
|---|---|
| Anthropic Claude (Claude Opus 5.5) via the Anthropic Messages API | main agent model |
| Google Gemini via an OpenAI-compatible model gateway | second provider on failover |
| Meta Llama 3.3 70B on Cloudflare Workers AI, via the same gateway | third provider on failover |

Python packages (from [`pyproject.toml`](pyproject.toml), versions locked in `uv.lock`):

| Package | License | Used for |
|---|---|---|
| [anthropic](https://github.com/anthropics/anthropic-sdk-python) | MIT | official SDK for the Claude API |
| [httpx](https://github.com/encode/httpx) | BSD-3-Clause | HTTP client for the OpenAI-compatible provider |
| [pydantic](https://github.com/pydantic/pydantic) | MIT | typed tool inputs, JSON Schema, config validation |
| [pytest](https://github.com/pytest-dev/pytest) | MIT | tests (development only) |
| [ruff](https://github.com/astral-sh/ruff) | MIT | lint and format (development only) |
| [mypy](https://github.com/python/mypy) | MIT | static type check (development only) |
| [httpx2](https://github.com/pydantic/httpx2) | BSD-3-Clause | HTTP transport of the Anthropic SDK; tests mock it (development only) |

Tooling: [uv](https://github.com/astral-sh/uv) (Apache-2.0 / MIT) manages Python and the lock file.

## License

MIT. See [LICENSE](LICENSE).
