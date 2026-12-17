# Decisions

Each decision has an ID, a date, what was decided, why, and how to undo it. A later decision that replaces an earlier one says
`Supersedes: <ID>`; earlier entries are not edited.

## D1 — Own agent loop, Python 3.12 with uv, static web front end (18 Dec 2026)

**Decided:** the agent loop (planner, executor, verifier), the tool registry and the trace are written in this repository in plain
Python 3.12, with dependencies managed by `uv` and locked in `uv.lock`. The HTTP API is a small Python service. The web page is static
HTML, CSS and ES modules with no bundler and no Node toolchain.

**Why:**
- Every part of the loop must be explainable line by line when judges ask about the code. A framework would hide the planning,
  retry and checking logic that the judging criteria score.
- The tests run the loop with a fake model client, so the whole suite runs offline and gives the same result every time.
- A static front end with no build step keeps the continuous-integration image small and removes a second language toolchain.

**Undo:** the loop sits behind one model-client interface and one tool-registry interface, so a framework can be put behind those
interfaces later without changing the domain layer or the tests.

## D2 — Built from scratch inside the official window (18 Dec 2026)

**Decided:** this repository starts empty inside the official build window (18 to 20 December 2026). No file, code, document or
design is copied from any earlier project, including the practice project built on a different problem from 9 to 11 December.
Open-source packages are allowed and each one is named in the README.

**Why:** the rules require all active solution design and coding to happen inside the build window, and pre-built projects are
disqualified. Stating the practice project openly in the README Timeline answers the question before a judge has to ask it.

**Undo:** none needed; this is a rule of the event.
