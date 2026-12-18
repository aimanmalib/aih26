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
- **Three roles** ([`engine/crew.py`](engine/crew.py)): a planner with no tools writes the checks; the executor runs them with
  every tool and keeps the plan current through `update_plan` after each tool result ([`engine/plan.py`](engine/plan.py)); an
  independent verifier with read-only tools sees only the staged decision and confirms or rejects it. A rejection undoes the
  decision and sends it back with the reason; if they still disagree, or the executor is cut off by a limit before the
  check, a person decides.
- **Memory across runs** ([`engine/memory.py`](engine/memory.py)): after each run, one note per decision goes to a file in
  `state/`; the next task about the same supplier or invoice is shown those notes. Switch it off in `config/agent.toml`.
- **Runs on its own** ([`engine/autorun.py`](engine/autorun.py)): `uv run python -m scripts.autorun` works every invoice
  dropped in the inbox folder, writes each result to an outbox, and queues only the decisions a person must approve.

The service and the page:

- **HTTP API** ([`api/app.py`](api/app.py)): `GET /health`, `POST /api/run` (starts a run, answers `202` with its ID),
  `GET /api/runs/<id>` (summary and full trace) and `GET /api/runs/<id>/events`, a server-sent-events stream that sends each
  trace step as it happens and resumes from the last step a browser saw. Runs execute on worker threads; a full queue answers
  `503`. Each visitor gets a few runs per hour and all visitors together a daily total, because the page calls a real model; the
  numbers are in [`config/server.toml`](config/server.toml), with a cap on public model spend per 24 hours. Every run on the page uses
  the three roles (`[agents] mode = "crew"`; `"single"` switches back to one agent) and a shared memory that keeps the supplier,
  invoice, outcome and reason code of each decision but not free text a visitor's invoice could have put there.
- **Page** ([`web/`](web)): paste an invoice or pick an example, watch the planner's plan, every model turn and tool call, and the
  verifier's verdict arrive, each under the role that did it, then read the decision
  (pay, hold or ask a person) with its evidence, tool-call count, seconds and model cost. An invoice slip moves past three gates as
  the run goes and turns red where it is stopped. Static HTML, CSS and one ES module; fonts from Google Fonts; text in English and Malay
  ([`web/i18n/`](web/i18n)).
- **Payables domain** ([`domains/payables/`](domains/payables)): eight read tools (supplier search and record, GSTIN check,
  purchase order lookup with a loose-number search as fallback, goods receipts, earlier invoices, payment history) and three
  write tools (`schedule_payment`, `hold_invoice`, `request_approval`). Before any write, the checker applies the policy in
  [`policy.toml`](domains/payables/policy.toml): GSTIN on file, account on file (no unverified bank change), no duplicate,
  three-way match of PO, goods received and amount, approval limits. Suppliers, GSTINs and accounts are invented.
- **Held-out scenarios and scorer**: 32 frozen held-out scenarios and 8 development scenarios
  ([`domains/payables/scenarios/`](domains/payables/scenarios)), each with the expected final state. The scorer
  ([`scorer.py`](domains/payables/scorer.py)) compares the decisions a run recorded with that state; no model grades the
  agent. `uv run python -m scripts.bench --split dev` runs them against the configured model; `--mode crew` runs the three
  roles (add `--memory state/memory.json` for memory); `--mode baseline` runs the same invoices with no tools.
- **Deploy** ([`deploy/`](deploy)): one container behind the host's proxy, health-checked; `deploy/deploy.sh --undur` returns
  to the previous image in one command, and `--status` shows what runs and what the rollback target is.

Run it locally: `uv run python -m api.app` (needs `ANTHROPIC_API_KEY`), then open `http://127.0.0.1:8080`.

Run the checks: `bash scripts/gerbang-ujian.sh` (lint, format, type check, tests; the tests use a scripted model and need no
network or key; the browser tests run the page in Chromium and in WebKit at iPhone 13 size). One live call per provider: `uv run python -m scripts.smoke_live` with keys set as in
[`.env.example`](.env.example).

## Status

- Problem statement: the official problem statements were not available when the build started, so the project is aligned for
  now to the published domain **06 Safe & Reliable Agentic Systems** (with 03 Intelligent Automation and 05 Domain-Specific
  Agentic Apps). If an official problem statement fits better, it will be quoted here word for word ([DESIGN.md](docs/DESIGN.md) §1).
- Live demo: <https://vouch.sasateguh.com/>.
- Test results: the held-out set is frozen (file hashes in [`docs/TEST-RESULTS.md`](docs/TEST-RESULTS.md)); held-out scores
  are not run yet. Every number this project reports comes from that file.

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
| [FastAPI](https://github.com/fastapi/fastapi) | MIT | HTTP API and static page serving |
| [Uvicorn](https://github.com/encode/uvicorn) | BSD-3-Clause | ASGI server that runs the API |
| [Playwright for Python](https://github.com/microsoft/playwright-python) | Apache-2.0 | browser tests in Chromium and WebKit, screenshots (development only) |
| [pytest](https://github.com/pytest-dev/pytest) | MIT | tests (development only) |
| [ruff](https://github.com/astral-sh/ruff) | MIT | lint and format (development only) |
| [mypy](https://github.com/python/mypy) | MIT | static type check (development only) |
| [httpx2](https://github.com/pydantic/httpx2) | BSD-3-Clause | HTTP transport of the Anthropic SDK; tests mock it (development only) |

Fonts, loaded from Google Fonts: [Figtree](https://github.com/erikdkennedy/figtree) and
[Geist Mono](https://github.com/vercel/geist-font), both under the SIL Open Font License 1.1.

Tooling: [uv](https://github.com/astral-sh/uv) (Apache-2.0 / MIT) manages Python and the lock file.

## License

MIT. See [LICENSE](LICENSE).
