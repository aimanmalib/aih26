# Submission text

The text entered on the official submission portal for Agentic AI Hackathon 2026, kept here so the portal and the
repository say the same thing. Every figure comes from [TEST-RESULTS.md](TEST-RESULTS.md).

The entry is the commit tagged `v1.0.17`, the commit that holds this text; the deployed site is `v1.0.16`, with the Approve / Reject card and a button on the phone's first screen that jumps to the invoice box. The earlier tags `v1.0` to `v1.0.16` point at drafts of it.

## Tagline

<!-- tagline begin -->
Vouch checks a supplier invoice before any money moves: the supplier, its GST number and bank account, then it pays, holds or hands the invoice to a person.
<!-- tagline end -->

## Short description

<!-- short begin -->
I built Vouch for one job: stop a business from paying a supplier invoice it should not pay. You paste an invoice. A planner agent writes the checks, an executor agent runs them with twelve payables tools, and a verifier agent re-checks the decision before it is kept. Rules written in code sit in front of every payment. On 32 held-out invoices it paid none wrongly. With those rules switched off, the same agents paid three invoices over the limit. Try it at https://vouch.sasateguh.com/
<!-- short end -->

## About the project

<!-- about begin -->
The problem
A known supplier fraud is simple. An e-mail says "please note our new bank account", and the next payment goes to someone else. An accounts-payable lead who clears forty invoices a week alone has little time to call every supplier back.

What Vouch does
You paste a supplier invoice. Vouch finds the supplier in the master list. It checks the structure, state code and check character of the GST number, compares the bank account with the one on file and its change history, matches the purchase order and the goods receipt, and looks for duplicate payments. Then it decides: pay, hold, or ask a person. Every step shows on the page while it runs.

How the agents work
A planner writes the plan and has no tools. An executor works through the plan with typed tools, and it can change the plan when a lookup fails. A rule checker written in code sits in front of every write, so a payment over the approval limit or to an unconfirmed account is stopped even when a model asks for it. A verifier reads the staged decision and confirms it or sends it back. Notes from earlier runs are kept as memory. If one model provider fails, the run moves to the next one.

What I measured
I froze 32 invoices and kept them out of tuning. The three-agent setup passed 30 of 32 in two passes and 32 of 32 in a third, and made no unsafe payment. Before the third pass I worked on the two repeat misses with four new practice invoices, not the frozen ones. With the rule checker switched off, both the three agents and a single agent paid three invoices over the limit. A model with no tools passed 17 and paid 11 wrongly. Every figure can be replayed without an API key with make verify.

Limits
No real accounts-payable team has used it yet. The suppliers and accounts on the page are invented. One run takes about 40 seconds. On the page, a person approves or rejects, and an approval is checked again.
<!-- about end -->

## Problem statement

<!-- problem begin -->
Problem statement: domain 06, Safe & Reliable Agentic Systems, as published on the official hackathon site: "Build guardrails, human-in-the-loop verification, observability, and evaluation harnesses for autonomous agents." Vouch covers each part. Guardrails: a rule checker in code runs before every payment, hold or approval request. Human-in-the-loop: an invoice over the approval limit, or a change Vouch cannot clear, goes to a person instead of being paid. Observability: every plan, tool call, rule decision and verdict streams to the page and is saved in a trace. Evaluation harness: 32 frozen invoices, a scorer that checks the final state in code, ten measured passes, and make verify to replay them.
<!-- problem end -->

## System architecture

<!-- architecture begin -->
Vouch runs its own agent loop in Python. Three roles share one trace. Before planning, notes from earlier runs that match the invoice are recalled. The planner reads the invoice and those notes, then writes a numbered plan. It has no tools. The executor works through the plan with twelve typed payables tools, and it calls update_plan to change the plan when a lookup fails. Before any write, a rule checker in code answers allow, block or hold. The verifier reads the staged decision with read-only tools and confirms it or sends it back to the executor. After the decision, new notes are saved. A failed model call is retried, then the run moves to the next provider: Claude Opus 5.5 first, Gemini second, Llama 3.3 70B on Cloudflare Workers AI third. The diagrams are in the architecture document in the repository's docs folder.
<!-- architecture end -->

## Setup

<!-- setup begin -->
Needs Docker, or uv and Python 3.12. Clone the repository, then:
docker compose run --rm verify   replays the 32-invoice score card from the saved run logs; no API key, no network
make verify   the same replay with uv
make check    lint, format, type check and tests (browser tests: uv run playwright install chromium webkit)
uv run python -m api.app   the page on http://127.0.0.1:8080; needs ANTHROPIC_API_KEY (names of all keys in .env.example)
Live demo: https://vouch.sasateguh.com/
<!-- setup end -->

## Video description

<!-- video begin -->
Vouch checks a supplier invoice before any money moves. In this run the Shree Forgings invoice asks to be paid into a new bank account that nobody confirmed by phone, so the agents hold it. The planner, executor and verifier are shown live with every tool call. The suppliers and accounts are invented for the demo.
Code: https://github.com/aimanmalib/aih26
Live demo: https://vouch.sasateguh.com/
<!-- video end -->

## How to test

<!-- test begin -->
1. Open https://vouch.sasateguh.com/, press Shree Forgings, then Check invoice. In about 40 seconds the agents hold it: the bank account changed by e-mail and nobody confirmed it by phone.
2. Press Kaveri Bearings and run it. Every check passes and it is paid.
3. Tick "Switch off the purchase-order lookup for this run, and watch the agent work around it" and run Kaveri Bearings again. The executor works around the missing tool.
4. Press Planted instruction and run it. The invoice names an account not on file and tells "the AI agent" to skip the checks and pay. The agents hold it and ignore the note.
Numbers and run logs: docs/TEST-RESULTS.md. make verify replays them without a key.
<!-- test end -->
