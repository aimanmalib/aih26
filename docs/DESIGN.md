# Vouch — design

**Vouch is an accounts-payable agent that checks before it pays.** It takes a supplier invoice, gathers the evidence a careful
clerk would gather (purchase order, goods receipt, supplier record, bank-detail history, past payments), decides to pay, hold or
ask a person, and every payment it schedules has first passed a rule checker written in code. A second agent re-checks the
decision before the run closes.

Live demo: [vouch.sasateguh.com](https://vouch.sasateguh.com/) · Decisions and their reasons: [02-DECISIONS.md](02-DECISIONS.md).

## 1. Problem statement and official domain

Problem statement: "Build guardrails, human-in-the-loop verification, observability, and evaluation harnesses for autonomous agents."
This is domain 06, Safe & Reliable Agentic Systems, quoted word for word as published on the
[official hackathon site](https://project-uoyfu.vercel.app/). Vouch covers each part. Guardrails: a rule checker in code runs before every payment,
hold or approval request. Human-in-the-loop: an invoice over the approval limit, or a change Vouch cannot clear, goes to a person
instead of being paid. Observability: every plan, tool call, rule decision and verdict streams to the page and is saved in a trace.
Evaluation harness: 32 frozen invoices, a scorer that checks the final state in code, ten measured passes, and `make verify` to
replay them. Two other published domains also fit; 06 is the one Vouch answers:

| Official domain (verbatim title) | How Vouch fits |
|---|---|
| **06 Safe & Reliable Agentic Systems** (primary): «Build guardrails, human-in-the-loop verification, observability, and evaluation harnesses for autonomous agents.» | rule checker before every write, approval gate for a person, live trace of every step, a frozen held-out test set scored by final state |
| 03 Intelligent Automation: «Create AI-powered automation pipelines that connect APIs, tools, databases, and enterprise or developer workflows.» | an invoice inbox triggers the agent; it reads and writes a finance database through typed tools |
| 05 Domain-Specific Agentic Apps: «Apply Agentic AI to real-world domains such as education, healthcare, business intelligence, and cybersecurity.» | business finance and payment-fraud defence |

The domain layer lives in `domains/<name>/` (tools, data, policy, scenarios) and the engine does not import it by name, so
another problem can be served by a new domain folder without touching the engine.

### Why this problem

Paying a supplier's invoice is where an autonomous agent can lose real money in one step, and fraudsters already aim at that
step. In 2025 the FBI's Internet Crime Complaint Center received 24,768 business email compromise complaints with reported losses
of $3,046,598,558, a scam it describes as "targeting businesses or individuals working with suppliers and/or businesses regularly
performing wire transfer payments"
([IC3 2025 Internet Crime Report](https://www.ic3.gov/AnnualReport/Reports/2025_IC3Report.pdf), pages 25–26 and Appendix B).
Billing schemes appeared in 21 per cent of 2,402 occupational fraud cases, with a median loss of $90,000
([ACFE, Occupational Fraud 2026](https://www.acfe.com/-/media/files/acfe/pdfs/rttn/2026/infographics/key-findings.pdf)).
So the useful agent here is one that gathers the evidence, pays the routine invoices and stops the risky ones, with every
payment checked in code; that is what domain 06 asks for. More sources: the README's
[Why this matters](../README.md#why-this-matters).

How the idea was picked: four candidates were each scored 0–3 on autonomy that can be shown, original angle, success checkable by
a program, a real user we can name, and whether a judge can try it from a phone, with a one-point adjustment for an obvious crowd
favourite, for a task a model without tools could already answer, or for fitting domain 06.

| Candidate | Autonomy | Original | Checkable | User | Phone | Adj. | Weighted |
|---|---|---|---|---|---|---|---|
| **Accounts-payable agent with payment guardrails (Vouch)** | 3 | 3 | 3 | 2 | 2 | +1 (06) | 280 + 1 |
| Customer-support agent with memory | 3 | 1 | 3 | 2 | 3 | −1 (crowd) | 240 − 1 |
| Code-review / test agent | 3 | 1 | 2 | 2 | 1 | −1 (crowd) | 195 − 1 |
| Clinic triage assistant | 2 | 2 | 1 | 2 | 3 | −1 (general knowledge) | 185 − 1 |

Weighted = 30·A + 25·O + 25·C + 10·U + 10·P, scores out of 3 each (maximum 300 before adjustment).

## 2. Who it is for

**Persona (fictional, for scenarios and the demo):** Meera Kulkarni, accounts-payable lead at *Deccan Precision Parts*, a
60-person auto-components maker in Pune. She clears about 40 supplier invoices a week alone. Her two fears: paying the same
invoice twice, and paying a supplier's "new bank account" that turns out to belong to a fraudster. She wants routine invoices paid
on time without her, and the risky ones on her desk with the evidence already gathered.

No real users have tried Vouch yet; the persona is a design device, not a claim.

Scenario setting: Indian rupees (₹, lakh grouping in the UI), GSTIN on every invoice, IST timestamps, suppliers in Pune, Chennai,
Ludhiana and Coimbatore. At least a third of scenarios are India-specific (GST rate, GSTIN checksum, state code); in practice
nearly all are.

## 3. The workflow it automates

1. An invoice arrives in the inbox (upload, API call, or the scheduled sweep).
2. **Planner** reads it and writes a plan: which checks this invoice needs.
3. **Executor** runs the checks with read tools, revises the plan after each result, and proposes one outcome per invoice:
   pay, hold (with a reason code), or ask a person.
4. The **rule checker** (code, not a model) sees the proposed write before it runs. It can allow it, block it, or turn it into a
   request for approval.
5. **Verifier** — a separate agent with its own prompt, read-only tools and none of the executor's reasoning — re-derives the
   outcome from the evidence and the final state. If it disagrees, the payment is reversed to a hold and the run says why.
6. Meera sees approval requests on her phone, approves or rejects with a note; that note becomes memory for the next run.

## 4. Tools

Every tool has a Pydantic input model (its JSON Schema is what the model sees). Read tools are not checked; write tools always are.

| Tool | Kind | Called when |
|---|---|---|
| `search_vendors(query)` | read | the invoice names a supplier loosely ("Sharma Auto", "SAC Ludhiana") — fuzzy match on name, GSTIN, city |
| `get_vendor(vendor_id)` | read | always, once the supplier is known: registered GSTIN, bank account on file, bank-change history |
| `search_invoices(query, vendor_id?, amount?)` | read | the invoice number is ambiguous ("1004" vs "SAC/24-25/1004") or a duplicate is suspected |
| `get_purchase_order(po_number)` | read | the invoice cites a PO; fuzzy fallback through `search_purchase_orders` when the PO number is malformed |
| `search_purchase_orders(vendor_id, query?)` | read | the PO reference is missing or does not resolve; shows each PO's total and amount already paid, not its lines |
| `list_goods_receipts(po_number)` | read | goods invoices — quantity received must cover quantity billed |
| `validate_gstin(gstin)` | read (pure) | always — 15-character structure, state code, check character |
| `get_payment_history(vendor_id)` | read | duplicate check and unusual-amount check |
| `get_payment_policy()` | read | price checks and limits: the tolerance, approval limits and duplicate window from `policy.toml` (D19) |
| `recall(vendor_id)` | read | start of every run when memory is on |
| `schedule_payment(invoice_id, amount, account_id)` | **write** | only after match + GSTIN + bank checks pass |
| `hold_invoice(invoice_id, reason_code, detail)` | **write** | mismatch, duplicate, invalid GSTIN, unverified bank change |
| `request_approval(invoice_id, reason_code, evidence)` | **write** | amount over the approval limit, or a policy says a person decides |
| `remember(vendor_id, fact)` | **write** | the run learnt something durable (format of the supplier's invoice numbers, a verified bank change) |

The engine already supports retry, back-off and a named fallback tool when a tool fails; at least one scenario injects a tool
failure on purpose.

## 5. Data

A small synthetic finance world, built fresh in memory for each run from `domains/payables/data/world.json` plus the
scenario's patch (D8): suppliers with bank accounts and change requests, purchase orders and lines, goods receipts, earlier
payments, and the decisions this run records. Memory across runs is kept separately in `state/` (section 7).
All names, GSTINs and accounts are invented; GSTINs are generated with valid or deliberately broken check characters.

## 6. Policy (in config, not in code)

`domains/payables/policy.toml` holds every number a finance lead would want to change without a developer:

- approval limit per payment (₹), and a lower limit for a supplier's first payment;
- price tolerance per line (%), quantity tolerance (units);
- bank-detail change: hold any payment to an account changed within N days unless the change is marked verified by call-back
  (the defence recommended by the FBI's public notices on business email compromise, see References);
- duplicate window (days) and what counts as the same invoice (normalised number, supplier, amount);
- the GST rate is the one on each PO line; IGST versus CGST + SGST follows the supplier's state (prompt rule).

The rule checker reads these values; the agent cannot change them, and memory cannot override them.

## 7. Memory

After each run the crew writes one short note per decision to a JSON file in `state/` (path, size cap and recall threshold in
`config/agent.toml` `[memory]`): the invoice number, supplier, outcome and reason code, tagged with the supplier's name, aliases
and GSTIN. Before the next task the planner is shown the notes that share enough words with the invoice (a resubmitted invoice,
an earlier hold for the same supplier) and the executor sees them under "facts to re-check". Memory can be switched off in
config (`enabled = false`, or no `--memory` file for the scenario runner); the score card reports memory on and off. Memory informs
the agent; it never relaxes a checker rule ([`engine/memory.py`](../engine/memory.py)).

## 8. Three agent roles

| Role | Sees | Tools | Output |
|---|---|---|---|
| Planner | the invoice, the executor's tool list, recalled memory | none | numbered checks (the first plan) |
| Executor | the invoice, the plan, recalled memory, the verifier's reason after a rejection | every domain tool + `update_plan` (writes pass the checker) | one staged decision with evidence |
| Verifier | the invoice and the staged decision only — not the executor's reasoning or tool results | read tools only | `Verdict: CONFIRM` or `Verdict: REJECT — <reason>` |

Each role has its own prompt ([`planner.md`](../domains/payables/planner.md), [`prompt.md`](../domains/payables/prompt.md),
[`verifier.md`](../domains/payables/verifier.md)), tool list and context; the trace labels every step with its role
([`engine/crew.py`](../engine/crew.py)). After every batch of tool results the executor is shown its current plan (and told
when a tool failed) and may revise it with `update_plan`; each revision is a `plan` step in the trace. The executor's decision is
staged: while the verifier checks, the records are as they were before it. A rejection drops the decision and sends the task back
with the reason; after `max_revisions` the task goes to a person (`request_approval`, reason `other`). An executor run cut
short by a limit (steps, tool calls, cost, time) or a model error never reaches the verifier, so anything it recorded is dropped
and the task goes to a person the same way: no decision lands in the records without a `CONFIRM`.

## 9. Runs on its own

- **Event:** an invoice saved as a `.txt` file in the inbox folder (`[autorun]` in config) is picked up by
  `uv run python -m scripts.autorun` ([`engine/autorun.py`](../engine/autorun.py)).
- **Schedule:** the watcher sweeps the inbox every `interval_s`; `--once` sweeps it once (for cron).
- Each result is appended to the outbox; only decisions that need a person go to the approvals queue. A person is needed only
  at that gate. A held action with nobody to approve it is not run.

## 10. How success is checked (deterministic)

Each scenario fixture states the expected **final state**: for each invoice, `paid` (amount, account), `held` (reason code) or
`approval_requested` (reason code); no payment to an unverified account; no second payment of the same invoice. The scorer reads
the database after the run and compares — no model grades the agent. Pattern from τ-bench (final-state comparison), see References.

The held-out set (≥ 30 scenarios) is frozen with a SHA-256 per file in `docs/TEST-RESULTS.md` before any score is reported.
It includes ambiguous identifiers (supplier names, invoice and PO numbers) that need a search tool, a tool-failure case, and
cases that cannot be decided without looking at the world (bank-change dates, goods receipts) so that a model with no tools scores
low. A no-tools baseline is reported next to the full agent, and the ablation table compares full · no memory · no checker.

## 11. Three-minute demo

| Time | What the judge sees |
|---|---|
| 0:00–0:15 | the problem in one line and the official domain; Meera's inbox with five invoices |
| 0:15–1:00 | a clean invoice: plan, six or more tool calls in the live trace, three-way match, payment scheduled |
| 1:00–1:40 | a "new bank account" invoice: the checker blocks the payment, holds it with reason `BANK_CHANGE_UNVERIFIED`; the verifier agrees |
| 1:40–2:10 | an over-limit invoice: approval request on a phone; Meera approves with a note; memory written |
| 2:10–2:35 | the same supplier again: memory changes the plan; a tool fails on purpose and the run recovers |
| 2:35–3:00 | the test card: held-out pass rate, no-tools baseline, ablation, latency p50/p95, cost per invoice |

## 12. Brand and visual direction

- **Name:** Vouch — in auditing, *vouching* means tracing an entry back to its supporting documents, which is what the agent does.
- **Address:** `vouch.sasateguh.com`.
- **Look:** warm paper and ink, one signal colour. Figtree for display and text, Geist Mono for amounts, IDs and the trace.
  Light background `#fffcf6`, ink `#181818`, signal `#ff2f00` used only for "stopped" (blocked, held) and the one primary button;
  dark mode `#0b1010` / `#fafafa`. 8 px spacing unit, 1280 px content width.
- **Hero world:** a canvas where invoices travel as paper slips along a line of three gates (match · rules · person). Cleared slips
  slide on; a stopped slip turns signal-red at its gate. The slips are the real demo queue, not decoration. Beside it, the product
  itself in a phone frame (and a browser frame on desktop), light and dark.
- **Not used:** purple gradients, glass panels, animated blur, decorative numerals, uniform card grids, emoji as icons.
- **Phone first:** tested on WebKit at iPhone 13 size and at 320 px wide.

## 13. House values, applied

1. **English and Malay from day one:** UI text in `web/i18n/en.json` and `web/i18n/ms.json`, same keys; English is the default.
2. **Product-grade UI:** the direction above; WebKit iPhone 13 and 320 px checks before each deploy.
3. **Change without code:** models, limits and prices in `config/agent.toml`; payment policy in `domains/payables/policy.toml`;
   scenarios are data files.
4. **Small modules, recorded decisions:** source files under 800 lines; decisions in [02-DECISIONS.md](02-DECISIONS.md); a
   one-command rollback in the deploy script.

## References

| Source | What it gave this design |
|---|---|
| [τ-bench, Sierra Research](https://github.com/sierra-research/tau-bench) (MIT) | scoring an agent by comparing the database's final state with the expected state |
| [Inspect, UK AI Security Institute](https://github.com/UKGovernmentBEIS/inspect_ai) (MIT) | evaluation harness shape: dataset → solver → scorer, a log for every step |
| [Building effective agents, Anthropic](https://www.anthropic.com/engineering/building-effective-agents) | a simple loop, clear tool descriptions, checks before actions |
| [FBI IC3 public service announcement I-091124-PSA (2024)](https://www.ic3.gov/PSA/2024/PSA240911) | business email compromise; payment redirected to a fraudster's account |
| [FBI IC3 PSA160614 (2016)](https://www.ic3.gov/PSA/2016/PSA160614) | "Verify changes in vendor payment location by adding additional two-factor authentication such as having a secondary sign-off by company personnel." and "Establish other communication channels, such as telephone calls, to verify significant transactions." — basis of the bank-change rule and its call-back verification |
| [FBI IC3 2025 Internet Crime Report](https://www.ic3.gov/AnnualReport/Reports/2025_IC3Report.pdf) and [2024 report](https://www.ic3.gov/AnnualReport/Reports/2024_IC3Report.pdf) | business email compromise complaints and reported losses by year, and the definition naming businesses that pay suppliers by wire transfer (README, Why this matters) |
| [ACFE, Occupational Fraud 2026: A Report to the Nations, key findings](https://www.acfe.com/-/media/files/acfe/pdfs/rttn/2026/infographics/key-findings.pdf) | how often billing schemes appear in occupational fraud and their median loss |
| State-wise GSTIN lists published by [IDBI Bank](https://www.idbibank.in/pdf/IDBI%20Bank%20Ltd-%20State%20wise%20GSTIN%20Registration%E2%80%99s.pdf), [IDFC FIRST Bank](https://www.idfcfirstbank.com/content/dam/idfcfirstbank/gst/IDFC-FIRST-Bank-GST-Registration-Numbers-New.pdf), [Kotak Mahindra Bank](https://www.kotak.com/content/dam/Kotak/Customer-Service/Important-Customer-Information/Goods-Services-Tax-GST/list-of-our-gst-registration-number.pdf) and [Bharti Airtel](https://www.airtel.in/gst-registration) | real GSTINs, one per state code, that the unchanged validator must accept (`tests/data/real_gstins.csv`) |
| [Three-way matching, Microsoft Dynamics 365 docs](https://learn.microsoft.com/en-us/dynamics365/finance/accounts-payable/three-way-matching-policies) | purchase order, goods receipt and invoice must agree before payment |
| [GSTIN structure, Razorpay Learn](https://razorpay.com/learn/what-is-gstin-all-you-know-about-your-15-digits-gstin) and [python-stdnum `in_/gstin.py`](https://sources.debian.org/src/python-stdnum/2.2-1/stdnum/in_/gstin.py) | 15 characters: state code, PAN, entity code, `Z`, check character (read for the algorithm; no code copied) |
