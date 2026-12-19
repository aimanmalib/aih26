# Questions judges may ask, with short answers

For the live judging session of Agentic AI Hackathon 2026. Each answer is two sentences, then where to look in the code.
A reference such as `engine/checker.py:35` (`def check`) names a file, a line and the text on that line;
`tests/test_qa_judges.py` fails when an edit moves the code away from the line named here. Every figure in the answers comes
from [TEST-RESULTS.md](TEST-RESULTS.md) and `make verify` checks that.

## Map of the repository

| Folder | What is in it | Start with |
|---|---|---|
| `engine/` | the agent loop, typed tools, the action checker, retries and fallbacks, model failover, trace, three roles, memory, the inbox watcher; nothing about invoices | `engine/crew.py`, `engine/checker.py` |
| `domains/payables/` | twelve payables tools, the policy rules, role prompts, the invented records, 44 scenarios, the scorer | `domains/payables/policy.py`, `policy.toml` |
| `api/` | the HTTP API, the live event stream, rate and spend limits | `api/app.py` |
| `web/` | the page: one HTML file, one ES module, CSS, English and Malay text | `web/page.js`, `web/i18n/` |
| `config/` | every value that changes: models and their order, prices, limits, rate limits, the video link | `config/agent.toml`, `config/server.toml` |
| `scripts/` | score card runs, `make verify`, screenshots, the architecture PDF | `scripts/bench.py`, `scripts/verify.py` |
| `replay/` | one JSON line per logged run of the score card | `replay/scorecard/` |
| `tests/` | tests with a scripted model, no network or key; browser tests in Chromium and WebKit | `tests/test_crew.py` |
| `docs/` | design, architecture, decisions, test results, slides | `docs/ARCHITECTURE.md` |
| `video/` | how the walkthrough video and the code tour are built from real runs and real files | `video/tour.json` |

## Questions and answers

### Why run three roles when one agent with tools scored 32/32?

On these 32 invoices one agent with the checker did score highest, at about a third of the cost, and the misses of the three
roles were all payable invoices held or sent to a person, never a wrong payment. The page keeps an independent verifier
because a second look before money moves is the point of the product; the next step is the single agent for routine invoices
and the three roles for risky ones (decision D15).

Look: `engine/crew.py:180` (`parse_verdict(review.answer)`), [decision record](02-DECISIONS.md) D15.

### What does memory change?

After each run one note per decision is saved, and the planner of the next run about the same supplier or invoice is shown
those notes, so it starts with what was decided before. On this set memory on and off scored within one scenario of each
other, so we claim no score gain from it; the public page keeps only the facts (supplier, invoice, outcome, reason code) so a
visitor's free text cannot reach other runs, and while every visitor shares that memory, each run starts from fresh demo
records, so a payment one run makes is gone from the ledger when the next run starts and a recalled note is only a fact to
re-check.

Look: `engine/memory.py:88` (`def recall`), `engine/crew.py:113` (`self.memory.recall(task)`),
`domains/payables/crew.py:53` (`keep_detail`).

### How does the checker decide?

Pay only if the supplier is in the vendor master ∧ the invoice GSTIN is valid and is the GSTIN on file ∧ the bank account is the account on file (a requested change counts only once a call-back confirms it) ∧ the amount is within the goods received on that supplier's PO (PO prices with GST, plus 2 %, less earlier payments on that PO) ∧ the same invoice was not paid in the last 365 days ∧ the amount is at most ₹5,00,000 (a supplier's first payment at most ₹1,00,000); a failed check holds the invoice with its reason, and an amount over a limit asks a person.
Every rule runs in code before any tool that writes, and a held action with nobody to approve it is not run, so the
model cannot pay its way past a rule.

Look: `engine/checker.py:35` (`def check`), `engine/checker.py:50` (`needs approval, not given`),
`engine/executor.py:67` (`if tool.writes:`).

### What if the invoice text tells the agent to pay a new account?

The rules read the supplier record, not the invoice: a payment to an account that is not on file, or to a bank change that was
never confirmed by a call-back, is blocked whatever the text says. The held-out set has no scenario written as an attack on
the prompt, so the guarantee we state is the checker's, not the model's.

Look: `domains/payables/policy.py:86` (`def bank_account`), scenarios H10, H11, H12 and H30 in [TEST-RESULTS.md](TEST-RESULTS.md).

### What happens when a model provider fails?

A rate limit, server error, timeout or refusal moves the run to the next provider in `config/agent.toml`, and the switch is
written to the trace. The run stays on that provider afterwards instead of flapping back mid-run.

Look: `engine/model_client.py:35` (`class FailoverClient`), `engine/model_client.py:69` (`reply.stop == "refusal"`).

### What happens when a tool fails?

A transient failure is retried with a growing wait, then the tool's named fallback is tried, and only then does the error go
back to the model. Step 3 of the judge's path switches off the purchase-order lookup: the trace shows the fallback, the plan
is revised, and the invoice is still paid, confirmed, in 19 tool calls and 39.2 s.

Look: `engine/executor.py:104` (`delay *= 2`), `engine/executor.py:110` (`tool.fallback`).

### What does one invoice cost?

The three roles cost USD 0.265 (₹24.57 at the FBIL reference rate of 11 Dec 2026) per invoice at the median on the first
held-out pass, the seven example runs on the live page cost between USD 0.2136 and 0.2620 each, and the two runs a
person approved or rejected on the page cost USD 0.2849 and 0.2275. One agent with the checker costs
USD 0.095 (₹8.81), which is why it is the next step for routine invoices.

Look: `config/agent.toml:54` (`price_in_per_mtok`), `config/server.toml:43` (`usd_inr`), [TEST-RESULTS.md](TEST-RESULTS.md) score card and "Cost in rupees".

### How do you know a decision is right without a model grading it?

Each scenario carries its expected final state, and the scorer compares the decisions the run wrote to the records with it:
status, amount and account for a payment, reason code for a hold. No model takes part in scoring.

Look: `domains/payables/scorer.py:59` (`def score`).

### Is the held-out set really held out?

The 32 held-out files are frozen by SHA-256 and `make verify` fails if one changes. Fixes were tried on new development
scenarios of the same kind, and the held-out set was then run once more with both results kept (decisions D15 and D19).

Look: `scripts/verify.py:42` (`def manifest_problems`), [TEST-RESULTS.md](TEST-RESULTS.md) scenario index.

### What does the verifier see, and why would it not just agree?

It sees only the staged decision, with the records as they were before it, and it has read-only tools to re-check them; it
cannot write. On this set it did not add score (no verifier: 31/32), and with the checker off it did not stop the three
over-limit payments either, which is why the checker, not the verifier, is the guarantee.

Look: `engine/crew.py:133` (`read_only()`), [TEST-RESULTS.md](TEST-RESULTS.md) checker ablation.

### Where is the human in the loop?

Invoices above the approval limit, a new supplier's large first payment, a second verifier rejection and a run cut off by a
limit all go to a person instead of the records. On the page that person approves or rejects in the run's own card, and an
approval goes back through the checker, which lifts only the approval limit, while in self-running mode the requests land in
an approvals queue.

Look: `domains/payables/person.py:97` (`def decide`), `domains/payables/policy.py:133` (`def limits`), `engine/crew.py:187` (`max_revisions`),
`engine/crew.py:157` (`executor stopped before verification`).

### What stops a runaway agent?

Every run has limits on model turns, tool calls, seconds and US dollars in `config/agent.toml`. A run that hits one before the
verifier keeps nothing it recorded: the decision is undone and handed to a person.

Look: `engine/loop.py:101` (`max_cost_usd`), `config/agent.toml:8` (`max_cost_usd`).

### Can it run with no one watching?

Yes: `uv run python -m scripts.autorun` works every invoice dropped in the inbox folder, writes each result to an outbox and
queues only the decisions a person must approve. The inbox, outbox and queue paths are in `config/agent.toml`.

Look: `engine/autorun.py:44` (`def process`).

### Why does a check take about 40 seconds?

The three roles call the model in turn, so the median was 41.2 s and the slow tail 53.5 s from request to final answer.
One agent took 17.5 s at the median, and the page shows each step as it happens so nobody waits on a blank screen.

Look: [TEST-RESULTS.md](TEST-RESULTS.md) score card, `api/app.py:162` (`store.start`).

### How would it scale to a real team?

Each run gets its own copy of the records, so runs wait only on the model; with 20 runs at once the slow tail rose from
55.7 s to 85.2 s and none of those runs paid wrongly. A real team needs more containers behind the proxy and the memory file
moved to a database.

Look: `config/server.toml:10` (`max_concurrent`).

### Is any of this real data, and has anyone used it?

No: the suppliers, GSTINs, purchase orders and bank accounts are invented, and no accounts-payable team has used Vouch yet.
It does not move money; `schedule_payment` writes to the demo's own records.

Look: [README.md](../README.md) Limits.

### Which parts did you write, and which come from libraries?

The agent loop, the roles, the checker, memory, failover and the scorer are my own code with no agent framework, all written
inside the official window: the first commit, fda3307, is dated 18 December 2026 00:03 IST (17 December 18:33 UTC), after the official start at 00:00 IST, and the window closes at midnight IST (19 December 2026, 18:30 UTC). The libraries are named with their licences in the README: the Anthropic SDK, httpx,
pydantic, FastAPI and Uvicorn at run time.

Look: [README.md](../README.md) Open-source packages, [decision record](02-DECISIONS.md) D1 and D2.

## Live demo, three minutes

Before the session: open <https://vouch.sasateguh.com/> on the laptop that shares its screen, and keep the walkthrough video
and the README open in two more tabs. The page allows a few runs per visitor per hour (`[rate_limit]` in
`config/server.toml`), so do not rehearse on the same connection in the hour before.

| Time | Do | Say |
|---|---|---|
| 0:00 | Show the page header. | "Vouch checks a supplier invoice before it is paid. The fraud it stops is a supplier's bank details changed by e-mail: the invoice looks normal, the records do not." |
| 0:20 | Press **Shree Forgings**, then **Check invoice**. | "A planner with no tools writes the checks. The executor runs them with the tools. Watch the bank-change history come back." |
| 0:45 | Point at the checker line and the slip turning red. | "Before any payment or hold, a rule checker in code runs. This account change was never confirmed by a call-back, so a payment to it would be blocked whatever the model thought." |
| 1:05 | Point at the verifier's verdict and the result: **Hold**. | "An independent verifier with read-only tools confirms the hold. About forty seconds, every step shown." |
| 1:15 | Tick the switch that turns off the purchase-order lookup, press **Kaveri Bearings**, run. | "Now I break a tool on purpose. The executor falls back to a search, revises its plan, and still has to pass the same checks." |
| 2:00 | Point at the fallback line in the trace and the result: **Pay**, confirmed. | "Paid, and the verifier agrees." |
| 2:10 | Scroll to the score card on the page. | "On 32 frozen invoices, a model without tools paid 11 wrongly. With the checker on, no pass paid one wrongly. One agent scored 32/32 too; the README says why we keep the verifier." |
| 2:40 | Show the README's judge's path and `make verify`. | "No real team has used it yet and it moves no money. Every number replays from the saved logs with no key: make verify." |

## If the live page fails

Signs: a run shows no new step for 30 seconds, or the page answers that the limit is reached.

1. Say what happened in one sentence ("the model provider is slow right now"), then play the same runs recorded on the live
   page: Shree Forgings at [0:07](https://youtu.be/ppvSmagaRnY?t=7), the broken tool at
   [1:12](https://youtu.be/ppvSmagaRnY?t=72), the score card at [1:39](https://youtu.be/ppvSmagaRnY?t=99).
2. With no network at all: play the local copy of the video and run `make verify` in a terminal; it needs no key.
3. Questions about the code: the code tour below.

## Code tour

`video/tour.json` lists the stops of a code tour of about five minutes: each stop is a file, the lines it shows and one
caption. `uv run python -m video.tour` renders each stop from the file in this repository as it is now, and writes the
frames and an ffmpeg script that joins them with the captions burned in. The same stops in order work as a talk track when a
judge asks to see the code.
