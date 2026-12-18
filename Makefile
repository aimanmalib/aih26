# Judge's commands. Needs uv (https://docs.astral.sh/uv/); no API key, no network beyond the package install.

.PHONY: verify check

# Replay the held-out score card from the saved run logs and compare every quoted figure with docs/TEST-RESULTS.md.
verify:
	uv run --frozen python -m scripts.verify

# Everything CI runs: lint, format, type check, tests (the browser tests need: uv run playwright install chromium webkit).
check:
	bash scripts/gerbang-ujian.sh
