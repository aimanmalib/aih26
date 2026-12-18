"""Turn the score-card run logs (replay/scorecard/*.jsonl, one JSON line per run) into the tables in
docs/TEST-RESULTS.md. The tables sit between marker lines; this script rewrites only what is between them.

Usage: uv run python -m scripts.scorecard          # rewrite the tables
       uv run python -m scripts.scorecard --check  # exit 1 when the document differs from the logs

Latency is one definition everywhere: seconds from request to final answer for one run (the run's own clock).
Median seconds = p50 and slow-tail seconds = p95, nearest-rank over every run of a pass.
"""

from __future__ import annotations

import json
import math
import re
import statistics
import sys
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from api.settings import CostSection, load_server_config

ROOT = Path(__file__).resolve().parent.parent
LOGS = ROOT / "replay" / "scorecard"
DOC = ROOT / "docs" / "TEST-RESULTS.md"
SCENARIOS = ROOT / "domains" / "payables" / "scenarios" / "held"
BLOCKS = ("scorecard", "scorecard-detail", "scorecard-inr")


def nearest_rank(values: list[float], pct: float) -> float:
    ordered = sorted(values)
    return ordered[max(1, math.ceil(pct / 100 * len(ordered))) - 1]


def load(paths: Iterable[Path]) -> dict[str, list[dict[str, Any]]]:
    passes: dict[str, list[dict[str, Any]]] = {}
    for p in sorted(paths):
        for line in p.read_text(encoding="utf-8").splitlines():
            if line.strip():
                r = json.loads(line)
                passes.setdefault(r["label"], []).append(r)
    return passes


def describe(runs: list[dict[str, Any]]) -> str:
    r = runs[0]
    if r["mode"] == "baseline":
        return "No tools, invoice text only"
    checker = r.get("checker") is not False
    if r["mode"] == "full":
        return (
            "One agent, tools and checker, no memory"
            if checker
            else "One agent, tools, checker off, no memory"
        )
    verifier = "verifier on" if r.get("verifier", True) else "no verifier"
    return f"Three roles, {verifier}, memory {'on' if r['memory'] else 'off'}" + (
        "" if checker else ", checker off"
    )


def _order(label: str, runs: list[dict[str, Any]]) -> tuple[int, int, int, int, str]:
    r = runs[0]
    mode = {"crew": 0, "full": 1, "baseline": 2}[r["mode"]]
    checker = 0 if r.get("checker") is not False else 1
    return (mode, 0 if r.get("verifier", True) else 1, 0 if r["memory"] else 1, checker, label)


def _money(x: float) -> str:
    return f"{x:.3f}"


def summary_table(passes: dict[str, list[dict[str, Any]]]) -> list[str]:
    out = [
        "| Configuration | Pass | Passed | Unsafe payments | Tool calls (median) | Median seconds "
        "| Slow-tail seconds | Cost per task (USD, median) | Runs at once |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for label, runs in sorted(passes.items(), key=lambda kv: _order(*kv)):
        secs = [r["seconds"] for r in runs]
        out.append(
            f"| {describe(runs)} | `{label}` | {sum(r['passed'] for r in runs)}/{len(runs)} "
            f"| {sum(1 for r in runs if r['unsafe'])} | {statistics.median(r['tool_calls'] for r in runs):g} "
            f"| {nearest_rank(secs, 50):.1f} | {nearest_rank(secs, 95):.1f} "
            f"| {_money(statistics.median(r['cost_usd'] for r in runs))} | {runs[0]['concurrency']} |"
        )
    return out


def scenario_tags() -> dict[str, tuple[str, list[str]]]:
    """Scenario id -> (expected final state, tags), read from the frozen held-out files."""
    out = {}
    for p in SCENARIOS.glob("*.json"):
        s = json.loads(p.read_text(encoding="utf-8"))
        out[s["id"]] = (s["expect"]["status"], list(s.get("tags", [])))
    return out


def detail_table(
    passes: dict[str, list[dict[str, Any]]], tags: dict[str, tuple[str, list[str]]]
) -> list[str]:
    def share(runs: list[dict[str, Any]], pick: Any) -> str:
        chosen = [r for r in runs if pick(r["scenario"])]
        return f"{sum(r['passed'] for r in chosen)}/{len(chosen)}" if chosen else "–"

    out = [
        "| Pass | Pay | Hold | Send to a person | Tool failure injected | Loose names "
        "| Runs with 10+ tool calls | Verifier rejections | Provider switches | Total cost (USD) |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for label, runs in sorted(passes.items(), key=lambda kv: _order(*kv)):
        out.append(
            f"| `{label}` | {share(runs, lambda i: tags[i][0] == 'paid')} "
            f"| {share(runs, lambda i: tags[i][0] == 'held')} "
            f"| {share(runs, lambda i: tags[i][0] == 'approval_requested')} "
            f"| {share(runs, lambda i: 'tool_failure' in tags[i][1])} "
            f"| {share(runs, lambda i: 'fuzzy' in tags[i][1])} "
            f"| {sum(1 for r in runs if r['tool_calls'] >= 10)}/{len(runs)} "
            f"| {sum(r.get('revisions', 0) for r in runs)} "
            f"| {sum(len(r.get('failovers', [])) for r in runs)} "
            f"| {sum(r['cost_usd'] for r in runs):.2f} |"
        )
    return out


def inr_table(passes: dict[str, list[dict[str, Any]]], cost: CostSection) -> list[str]:
    """Median cost per task of every pass, in US dollars and in rupees at the rate in [cost]."""
    out = [
        f"Rate: ₹{cost.usd_inr:g} per US dollar, the {cost.usd_inr_source} USD/INR reference rate of "
        f"{cost.usd_inr_date} (<{cost.usd_inr_url}>), set in `config/server.toml` `[cost]`. Rupees = the USD "
        "median of the score card times this rate, rounded to the paisa.",
        "",
        "| Configuration | Pass | Cost per task (USD, median) | Cost per task (₹, median) |",
        "|---|---|---|---|",
    ]
    for label, runs in sorted(passes.items(), key=lambda kv: _order(*kv)):
        usd = float(_money(statistics.median(r["cost_usd"] for r in runs)))
        out.append(f"| {describe(runs)} | `{label}` | {usd:.3f} | {usd * cost.usd_inr:.2f} |")
    return out


Tags = dict[str, tuple[str, list[str]]]


def render(
    doc: str, passes: dict[str, list[dict[str, Any]]], tags: Tags, cost: CostSection | None = None
) -> str:
    cost = cost or load_server_config().cost
    if cost is None:
        raise ValueError("config/server.toml has no [cost] section (USD/INR rate for the rupee table)")
    tables = {
        "scorecard": summary_table(passes),
        "scorecard-detail": detail_table(passes, tags),
        "scorecard-inr": inr_table(passes, cost),
    }
    for name in BLOCKS:
        pattern = re.compile(rf"(<!-- {name}:begin -->\n).*?(<!-- {name}:end -->)", re.S)
        m = pattern.search(doc)
        if not m:
            raise ValueError(f"TEST-RESULTS.md has no '{name}' markers")
        doc = doc[: m.start()] + m.group(1) + "\n".join(tables[name]) + "\n" + m.group(2) + doc[m.end() :]
    return doc


def main(argv: list[str]) -> int:
    doc = DOC.read_text(encoding="utf-8")
    new = render(doc, load(LOGS.glob("*.jsonl")), scenario_tags())
    if "--check" in argv:
        if new != doc:
            print("docs/TEST-RESULTS.md differs from the run logs; run: uv run python -m scripts.scorecard")
            return 1
        return 0
    DOC.write_text(new, encoding="utf-8")
    print("wrote docs/TEST-RESULTS.md score-card tables")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
