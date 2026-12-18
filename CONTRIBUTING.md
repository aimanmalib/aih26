# Contributing

Thank you for looking at Vouch. Bug reports, test scenarios and small focused pull requests are welcome.

## Set up

1. Install [uv](https://docs.astral.sh/uv/) (it installs Python 3.12 for you).
2. `uv sync --frozen`
3. For the browser tests: `uv run playwright install chromium webkit`

No API key is needed to develop: the tests drive the agents with a scripted model.

## Before you open a pull request

- `make check` — lint, format check, type check and the full test suite (the same steps CI runs).
- `make verify` — replays the held-out score card from the saved run logs and compares every figure quoted in
  [`docs/TEST-RESULTS.md`](docs/TEST-RESULTS.md). If your change moves a figure, regenerate the table with the script named
  in that file; do not edit numbers by hand.
- Add a test that fails without your change.

## Where things live

- Rules the checker applies (limits, tolerances, duplicate window): [`domains/payables/policy.toml`](domains/payables/policy.toml).
- Model names, order and prices: [`config/agent.toml`](config/agent.toml); no model IDs in Python.
- Page text: [`web/i18n/en.json`](web/i18n/en.json) and [`web/i18n/ms.json`](web/i18n/ms.json) — the same keys in both.
- Design decisions and their reasons: [`docs/02-DECISIONS.md`](docs/02-DECISIONS.md). A change that reverses one adds a new
  entry that names the one it replaces.

## Commits and pull requests

Keep commits small with a message that says what changed and why. Fill in the pull request template. By contributing you
agree that your work is released under the [MIT licence](LICENSE) and that you follow the [code of conduct](CODE_OF_CONDUCT.md).
