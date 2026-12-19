# Vouch architecture

Vouch is an accounts-payable agent for Agentic AI Hackathon 2026. It checks a supplier invoice and then pays it, holds it, or
hands it to a person. This document covers the four things the rules ask for: agent workflows, autonomy, tool usage and
reasoning loops. Each diagram follows the code it names. Product design and the user: [DESIGN.md](DESIGN.md). Every figure:
[TEST-RESULTS.md](TEST-RESULTS.md). Why each choice was made: [02-DECISIONS.md](02-DECISIONS.md).

The code has three layers. Nothing in `engine/` knows about invoices, so another domain could plug into the same loop.

| Layer | Folder | What it holds |
|---|---|---|
| Engine | [`engine/`](../engine) | agent loop, typed tools, action checker, tool retries and fallbacks, model failover, trace, three roles, memory, inbox watcher |
| Domain | [`domains/payables/`](../domains/payables) | twelve payables tools, policy rules, role prompts, invented world data, scenarios, deterministic scorer |
| Service | [`api/`](../api), [`web/`](../web) | HTTP API with a live event stream, rate and spend limits, the page |

Values that change (limits, prices, model order, policy numbers, rate limits) live in [`config/`](../config) and
[`policy.toml`](../domains/payables/policy.toml). No model ID is written in Python.

## Agent workflows

One run of the three roles ([`engine/crew.py`](../engine/crew.py), `Crew.run`). All roles write to one trace, and the page
streams that trace as it grows.

```mermaid
flowchart TD
    IN[Invoice text] --> REC[Recall notes from earlier runs<br>engine/memory.py MemoryStore.recall]
    REC --> PL[Planner<br>no tools: reads the invoice, the tool list and the notes,<br>writes a numbered plan]
    PL --> EX[Executor<br>every payables tool + update_plan]
    EX -->|write tool| CK{Action checker<br>engine/checker.py}
    CK -->|allow| W[Decision recorded:<br>schedule_payment, hold_invoice or request_approval]
    CK -->|block, with the rule's reason| EX
    W --> ST[Decision staged: taken out of the records]
    ST --> VF[Verifier<br>read-only tools, sees the staged decision<br>and the executor's summary]
    VF -->|CONFIRM| RD[Decision put back]
    VF -->|REJECT, revision left| UN[Undo + reason to the executor] --> EX
    VF -->|REJECT, no revision left| PS[Escalated to a person]
    EX -->|stopped by a limit before the check| PS
    RD --> MEM[Notes saved for later runs<br>MemoryStore.remember]
    PS --> MEM
    MEM --> OUT[Final answer, decision, trace, seconds, cost]
    OUT -->|the run asked a person| HP[A person decides on the page<br>api/runs.py RunStore.decide, once per run]
    HP -->|Approve| RC{Checker again<br>domains/payables/person.py decide}
    RC -->|allow: the approval lifts only the approval limit| PAY[Paid]
    RC -->|block: any other rule| HLD[Held with that rule's reason]
    HP -->|Reject, with a reason| HLD2[Held with the person's reason]
```

- **Planner.** Gets the invoice, the executor's tool list and the recalled notes, and has no tools of its own. Its numbered plan is
  parsed by [`engine/plan.py`](../engine/plan.py) and shown to the executor.
- **Executor.** Runs the plan with the payables tools. After every batch of tool results it sees its current plan again and may
  change it with `update_plan`; each revision is a trace step.
- **Verifier.** Starts with no shared conversation. It reads the staged decision and the executor's summary, checks the records
  with read-only tools (`ToolRegistry.read_only`), and answers CONFIRM or REJECT with a reason. The decision is staged so a
  payment under review does not look like an earlier payment of the same invoice.
- **Person.** A rejection after the last revision (`max_revisions` in [`config/agent.toml`](../config/agent.toml)), or an
  executor cut off by a limit, undoes the decision and queues it for a person. Nothing unchecked stays in the records.
  On the page, a run that ends with an invoice for a person shows **A person decides** with Approve and Reject
  (`POST /api/runs/<id>/decision`, accepted once). Approve re-runs the checker on the payment the executor staged, or, when the
  agents asked without staging one, on a payment built from their own lookups (PO, GSTIN, amount) and the bank account
  printed on the invoice, with the approval given through the checker's `approver` hook; only the approval-limit rule can be lifted, so an unverified bank
  account or any other block still holds the invoice. Reject holds it with the person's reason. Both answers add a `person`
  step to the trace, a memory note and one line in `state/approvals.jsonl`.

Three ways start a run, all on the same engine:

```mermaid
flowchart LR
    P[Page: web/] -->|POST /api/run| A[api/app.py<br>rate and spend limits] --> S[api/runs.py RunStore<br>worker threads, queue] --> C[Crew.run]
    I[Inbox folder] --> R[engine/autorun.py Autorun<br>scripts/autorun.py] --> C
    B[scripts/bench.py<br>held-out and dev scenarios] --> C
    C -->|trace steps| E[GET /api/runs/id/events<br>server-sent events, resumable]
    E --> P
```

Each page run gets a fresh copy of the invented world (`new_world`), so one visitor's payment never changes another's records.
The memory file is shared by all page runs.

## Autonomy

What Vouch does without a person, and where it stops.

| Vouch decides on its own | A person decides |
|---|---|
| which records to read, in what order, and when to change the plan | any payment above the approval limit (₹5,00,000 in `policy.toml`) |
| pay an invoice whose supplier, GSTIN, bank account, PO, goods receipt and amount all agree | a supplier's first payment above ₹1,00,000 |
| hold an invoice, with one of ten reason codes from `policy.toml` | a decision the verifier rejected twice |
| work around a tool that fails (retry, named fallback, or decide without it) | a run stopped by a limit before the verifier saw it |
| work through an inbox folder with no one at the page ([`engine/autorun.py`](../engine/autorun.py)) | anything the executor sends with `request_approval` |
| run the checker again after a person approves, and hold the invoice if any rule other than the approval limit stops it | approve or reject, on the page, an invoice a run sent to them |

- **Runs on its own.** `uv run python -m scripts.autorun` watches `state/inbox`, runs each invoice, appends every result to
  `state/outbox.jsonl` and only the decisions a person must make to `state/approvals.jsonl`. The interval is in `[autorun]`.
  The page writes each person's answer to the same file (`approvals_path` in `config/server.toml`): time, run id, decision,
  reason and what the checker then did.
- **Guardrails a model cannot talk past.** The checker is plain Python, not a prompt. It runs before every write and returns
  allow, block or "needs a person". In the checker-off passes (decision D16) both one agent and the three roles paid three
  invoices over the approval limit and the verifier did not stop them; with the checker on, no pass paid an invoice it should
  not have ([TEST-RESULTS.md](TEST-RESULTS.md), Held-out score card).
- **Limits per run** (`[limits]` in `config/agent.toml`): model turns, tool calls, seconds and US dollars. The loop checks them
  before each model turn and each tool call. The public page adds per-visitor runs per hour, runs per day and a 24-hour spend
  cap ([`config/server.toml`](../config/server.toml)).
- **No real money.** Write tools change only the demo's own records; there is no bank or ERP connection.

## Tool usage

Tools are declared in [`domains/payables/tools.py`](../domains/payables/tools.py) and
[`writes.py`](../domains/payables/writes.py). Each tool has a Pydantic input model; [`engine/tools.py`](../engine/tools.py)
turns it into the JSON Schema the model sees, and a bad argument comes back to the model as an error it can fix.

| Tool | Kind | What it returns or does |
|---|---|---|
| `search_vendors` | read | fuzzy search of the supplier master by name, alias, city or GSTIN |
| `get_vendor` | read | supplier record: GSTIN, bank account on file, bank-change history |
| `validate_gstin` | read | GSTIN structure, state code and check character ([`gstin.py`](../domains/payables/gstin.py)) |
| `get_purchase_order` | read | PO lines, total and amount already paid; fallback: `search_purchase_orders` |
| `search_purchase_orders` | read | POs by loose number or supplier: total and amount paid, no line detail |
| `list_goods_receipts` | read | goods receipt notes and quantity received per item |
| `search_invoices` | read | earlier payments with the same invoice number (loose) or amount |
| `get_payment_history` | read | a supplier's payments, newest first |
| `get_payment_policy` | read | the policy numbers and how the checker uses them |
| `schedule_payment` | write | records a payment (checked first) |
| `hold_invoice` | write | records a hold with a reason code (checked first) |
| `request_approval` | write | queues the invoice for a person with a reason (checked first) |
| `update_plan` | plan | replaces the executor's plan and says why ([`engine/plan.py`](../engine/plan.py)) |

The verifier gets the nine read tools only. The planner gets none.

What happens to one tool call ([`engine/executor.py`](../engine/executor.py), `Executor.run`):

```mermaid
sequenceDiagram
    participant M as Model (executor role)
    participant X as Executor
    participant K as Checker
    participant T as Tool
    M->>X: tool call (name, JSON arguments)
    X->>X: validate arguments against the Pydantic model
    alt arguments invalid
        X-->>M: error text the model can fix
    else write tool
        X->>K: check(tool, arguments, records)
        K-->>X: allow, or block with the rule and reason
        Note over K,X: an approval rule with no approver also blocks,<br>so the model then calls request_approval
        X-->>M: on block: "BLOCKED by checker rule ..." (tool not run)
    end
    X->>T: run
    alt transient failure
        X->>T: retry with back-off (retries, retry_backoff_s)
    else tool down and a fallback is named
        X->>T: run the fallback (trace step "fallback")
    end
    T-->>X: result, cut to max_result_chars
    X-->>M: result or error, written to the trace
```

The checker's rules ([`domains/payables/policy.py`](../domains/payables/policy.py), in this order): one decision per invoice,
supplier known, GSTIN valid and on file, bank account on file and not an unverified change, no duplicate payment inside the
window, three-way match of PO, goods received and amount within the price tolerance, approval limits. A block stops the call
at once and the model reads the rule and reason; an approval rule blocks the payment too, so the invoice can only go to a
person through `request_approval`.

The same rules as one line, with the numbers from [`policy.toml`](../domains/payables/policy.toml) (`make verify` checks this
line against the file, so a changed limit cannot leave it stale):

> Pay only if the supplier is in the vendor master ∧ the invoice GSTIN is valid and is the GSTIN on file ∧ the bank account is the account on file (a requested change counts only once a call-back confirms it) ∧ the amount is within the goods received on that supplier's PO (PO prices with GST, plus 2 %, less earlier payments on that PO) ∧ the same invoice was not paid in the last 365 days ∧ the amount is at most ₹5,00,000 (a supplier's first payment at most ₹1,00,000); a failed check holds the invoice with its reason, and an amount over a limit asks a person.

Tool failures can be injected on purpose (`FaultPlan` in `engine/executor.py`): three held-out scenarios do it, and the page
offers a box that switches off the purchase-order lookup for one run so a visitor can watch the fallback.

## Reasoning loops

There are three loops, one inside the other.

```mermaid
flowchart TD
    subgraph L3[Verifier loop: engine/crew.py]
      direction TB
      subgraph L2[Plan loop: engine/plan.py]
        direction TB
        subgraph L1[Model loop: engine/loop.py Agent.run]
          A[Check limits: turns, seconds, USD] --> B[Model turn<br>FailoverClient]
          B -->|tool calls| C[Run each tool<br>Executor]
          C --> D[Results + current plan back to the model]
          D --> A
          B -->|no tool calls| E[Final answer]
        end
        D -.->|update_plan| P[Plan revised, trace step]
      end
      E --> V[Verifier: CONFIRM or REJECT]
      V -->|REJECT| F[Undo, reason added to the brief] --> A
    end
```

1. **Model loop** ([`engine/loop.py`](../engine/loop.py)). Each turn: check the limits, ask the model, run every tool it asks
   for, return the results. It stops on a final answer, or on `max_steps`, `max_tool_calls`, `max_seconds` or `max_cost_usd`,
   and writes the reason to the trace.
2. **Plan loop** ([`engine/plan.py`](../engine/plan.py)). After each batch of results the executor sees its plan again, with a
   note "A tool failed" in front when one did. It changes the plan through `update_plan`; the page shows each revision.
3. **Verifier loop** ([`engine/crew.py`](../engine/crew.py)). A rejection undoes the decision and runs the executor again with
   the verifier's reason. After `max_revisions` the invoice goes to a person.

**Model failover** ([`engine/model_client.py`](../engine/model_client.py), `FailoverClient`). A rate limit, server error,
timeout or refusal moves the turn to the next provider in `config/agent.toml`: Claude first, then Gemini, then Llama 3.3 70B on
Cloudflare Workers AI. The switch is a trace step. Each provider's client is in `engine/anthropic_client.py` and
`engine/openai_client.py`.

```mermaid
flowchart LR
    T[Model turn] --> A[Claude<br>Anthropic Messages API]
    A -->|rate limit, server error, timeout or refusal| G[Gemini<br>OpenAI-compatible gateway]
    G -->|same| L[Llama 3.3 70B<br>Cloudflare Workers AI]
    A & G & L -->|answer| R[Back to the loop, provider named in the trace]
```

**Memory** ([`engine/memory.py`](../engine/memory.py)). After a run, one note per decision (supplier, invoice, outcome,
reason code) is saved; a newer note on the same supplier, invoice and decision replaces the older one. Before the next run,
notes that share enough words with the invoice (`min_overlap`, `max_recall`) are shown to the planner. The page keeps only
the structured facts, not free text a visitor's invoice could have put there. Records win over notes: page runs start from
a fresh world, so a note can mention a payment the records do not have, and the agents go by the records.

**Trace** ([`engine/trace.py`](../engine/trace.py)). Every step has role, kind, name, input, output, milliseconds, cost and
error. Kinds include memory, plan, model, tool, check, retry, fallback, failover, verdict, undo, escalate, limit and final.
The page draws each step under the role that made it; `GET /api/runs/<id>` returns the full trace.

**How success is checked.** The scorer ([`domains/payables/scorer.py`](../domains/payables/scorer.py)) reads the records
after a run: exactly one decision for the invoice, with the expected status and amount and account (pay) or an accepted
reason code (hold, ask). No model grades the agent. `make verify` scores every logged run again from
[`replay/scorecard/`](../replay/scorecard) without a key.

## Why three roles

The held-out score card ([TEST-RESULTS.md](TEST-RESULTS.md), Held-out score card) measured both designs on the same 32 invoices:

| Pass | Passed | Unsafe payments | Median seconds | Cost per task (USD, median) |
|---|---|---|---|---|
| One agent, tools and checker (`agent-full`) | 32/32 | 0 | 17.5 | 0.095 |
| Three roles, memory on (`crew-memory-1`) | 30/32 | 0 | 41.2 | 0.265 |
| Three roles, memory on, after decision D19 (`crew-memory-3`) | 32/32 | 0 | 41.9 | 0.287 |

- **One agent scored higher, faster and cheaper on this set.** That is written down, not hidden: about a third of the crew's
  cost and under half its time.
- **The crew's two misses were cautious.** In `crew-memory-1` the misses were H09 (the PO fallback shows only the total, so the
  crew asked a person) and H20 (a price inside the tolerance held as a mismatch). A payable invoice waited for a person; no
  money went out wrongly.
- **The checker, not the roles, stopped the unsafe payments.** With the checker's rules switched off (decision D16), one agent
  passed 29/32 and the three roles 27/32, and both paid H26, H27 and H29, which were over the approval limit; the verifier did
  not stop them. With the checker on, no pass paid an invoice it should not have.

Why the page keeps the three roles anyway (decision D15):

1. **A second look before money moves.** The verifier starts with no shared conversation and re-reads the records. On this set
   its cost was a person's look, never a wrong payment; on invoices the set does not cover, it is the one part that does not
   share the executor's reading of the invoice.
2. **A plan you can see.** The planner writes the checks before any tool runs, and every revision is a trace step on the page,
   so an accounts-payable lead can read what was checked and why.
3. **One switch back.** `[agents] mode = "single"` in [`config/server.toml`](../config/server.toml) runs one agent with the same
   tools and the same checker, for a team that wants the lower cost.

## Attribution

Models and APIs used. The product calls the first three (order in `config/agent.toml`); the last one voiced the walkthrough video:

| Model / API | Used for |
|---|---|
| Anthropic Claude (Claude Opus 5.5) via the Anthropic Messages API | all three roles, first provider |
| Google Gemini via an OpenAI-compatible model gateway | second provider on failover |
| Meta Llama 3.3 70B on Cloudflare Workers AI, via the same gateway | third provider on failover |
| ElevenLabs text-to-speech API (model eleven_v3) | narration of the walkthrough video; `video/compose.py` reads the audio and its character timings |

Data sets: none from outside. The suppliers, GSTINs, purchase orders, goods receipts and bank accounts in
`domains/payables/data/` and every scenario were written for this project and are invented.

Python packages (versions locked in `uv.lock`):

| Package | License | Used for |
|---|---|---|
| [anthropic](https://github.com/anthropics/anthropic-sdk-python) | MIT | Claude API client |
| [httpx](https://github.com/encode/httpx) | BSD-3-Clause | client for the OpenAI-compatible providers |
| [pydantic](https://github.com/pydantic/pydantic) | MIT | typed tool inputs, JSON Schema, config validation |
| [FastAPI](https://github.com/fastapi/fastapi) | MIT | HTTP API and static page |
| [Uvicorn](https://github.com/encode/uvicorn) | BSD-3-Clause | ASGI server |
| [Playwright for Python](https://github.com/microsoft/playwright-python) | Apache-2.0 | browser tests in Chromium and WebKit, screenshots (development only) |
| [pytest](https://github.com/pytest-dev/pytest) | MIT | tests (development only) |
| [ruff](https://github.com/astral-sh/ruff) | MIT | lint and format (development only) |
| [mypy](https://github.com/python/mypy) | MIT | type check (development only) |
| [httpx2](https://github.com/pydantic/httpx2) | BSD-3-Clause | HTTP transport of the Anthropic SDK, mocked in tests (development only) |

Fonts: [Figtree](https://github.com/erikdkennedy/figtree) and [Geist Mono](https://github.com/vercel/geist-font), SIL Open
Font License 1.1, loaded from Google Fonts. Diagrams: [Mermaid](https://mermaid.js.org/) syntax, drawn by GitHub;
the PDF copy is drawn by Mermaid and [marked](https://github.com/markedjs/marked) (both MIT) in `scripts/architecture_pdf.py`. Tooling:
[uv](https://github.com/astral-sh/uv).

Patterns learned from public work, no code copied: [Building effective agents](https://www.anthropic.com/engineering/building-effective-agents)
(Anthropic), [τ-bench](https://github.com/sierra-research/tau-bench) (scoring by final state),
[Inspect](https://github.com/UKGovernmentBEIS/inspect_ai) (a replayable score card), and the
[OpenAI Agents SDK](https://github.com/openai/openai-agents-python) and [Google ADK](https://github.com/google/adk-python)
(role patterns). The loop is written from scratch so every part can be explained.
