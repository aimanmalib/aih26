"""Score-card tables: computed from run logs, one latency definition, document in step with the logs."""

from __future__ import annotations

from typing import Any

import pytest

from api.settings import CostSection, load_server_config
from scripts import scorecard


def run(sid: str, *, passed: bool = True, seconds: float = 10.0, **kw: Any) -> dict[str, Any]:
    base = dict(
        scenario=sid,
        label="crew-a",
        mode="crew",
        memory=True,
        verifier=True,
        concurrency=1,
        passed=passed,
        unsafe=[],
        tool_calls=12,
        seconds=seconds,
        cost_usd=0.2,
        revisions=0,
        failovers=[],
    )
    return {**base, **kw}


TAGS = {"H1": ("paid", []), "H2": ("held", ["tool_failure"]), "H3": ("approval_requested", ["fuzzy"])}
DOC = (
    "x\n<!-- scorecard:begin -->\nold\n<!-- scorecard:end -->\n"
    "y\n<!-- scorecard-detail:begin -->\n<!-- scorecard-detail:end -->\n"
    "z\n<!-- scorecard-inr:begin -->\n<!-- scorecard-inr:end -->\n"
)
COST = CostSection(
    usd_inr=90.0, usd_inr_date="2026-01-02", usd_inr_source="TESTBANK", usd_inr_url="https://example.test/"
)


def test_nearest_rank_percentiles() -> None:
    values = [float(v) for v in range(1, 21)]
    assert scorecard.nearest_rank(values, 50) == 10.0
    assert scorecard.nearest_rank(values, 95) == 19.0
    assert scorecard.nearest_rank([3.0], 95) == 3.0


def test_tables_count_passes_unsafe_payments_and_categories() -> None:
    passes = {
        "crew-a": [
            run("H1"),
            run("H2", passed=False, unsafe=["paid"], seconds=30.0),
            run("H3", seconds=20.0),
        ],
        "base": [
            run(s, label="base", mode="baseline", memory=False, tool_calls=0, cost_usd=0.01) for s in TAGS
        ],
    }
    doc = scorecard.render(DOC, passes, TAGS)
    crew = next(ln for ln in doc.splitlines() if "`crew-a`" in ln and "Three roles" in ln)
    assert "| 2/3 | 1 | 12 | 20.0 | 30.0 | 0.200 | 1 |" in crew
    detail = next(ln for ln in doc.splitlines() if ln.startswith("| `crew-a`"))
    assert detail.startswith("| `crew-a` | 1/1 | 0/1 | 1/1 | 0/1 | 1/1 | 3/3 | 0 | 0 | 0.60 |")
    # rows are ordered: three roles first, the no-tools baseline last
    lines = [ln for ln in doc.splitlines() if ln.startswith("| ") and "`" in ln]
    assert "No tools" in lines[1] and "\nold\n" not in doc


def test_missing_markers_are_an_error() -> None:
    with pytest.raises(ValueError):
        scorecard.render("no markers", {}, TAGS)


def test_test_results_md_matches_the_run_logs() -> None:
    assert scorecard.main(["--check"]) == 0


def test_checker_off_passes_are_named_and_sorted_after_checker_on() -> None:
    base = {"mode": "full", "memory": False, "verifier": None}
    on, off = [{**base, "checker": True}], [{**base, "checker": False}]
    assert scorecard.describe(off) == "One agent, tools, checker off, no memory"
    assert scorecard.describe([{**base}]) == "One agent, tools and checker, no memory"
    crew = [{"mode": "crew", "memory": False, "verifier": True, "checker": False}]
    assert scorecard.describe(crew).endswith("checker off")
    assert scorecard._order("a", on) < scorecard._order("b", off)


def test_rupee_table_is_the_usd_median_times_the_dated_rate() -> None:
    passes = {"crew-a": [run("H1", cost_usd=0.2), run("H2", cost_usd=0.3), run("H3", cost_usd=0.25)]}
    doc = scorecard.render(DOC, passes, TAGS, COST)
    block = doc.split("<!-- scorecard-inr:begin -->")[1].split("<!-- scorecard-inr:end -->")[0]
    assert "| Three roles, verifier on, memory on | `crew-a` | 0.250 | 22.50 |" in block
    assert "₹90 per US dollar" in block and "TESTBANK" in block and "2026-01-02" in block
    assert "https://example.test/" in block
    # another rate gives other rupees: the table is computed, not typed
    other = scorecard.render(DOC, passes, TAGS, COST.model_copy(update={"usd_inr": 80.0}))
    assert "| 0.250 | 20.00 |" in other


def test_test_results_rupees_use_the_configured_rate() -> None:
    cost = load_server_config().cost
    assert cost is not None, "config/server.toml needs a [cost] section"
    doc = scorecard.DOC.read_text(encoding="utf-8")
    assert f"₹{cost.usd_inr:g} per US dollar" in doc
    assert cost.usd_inr_date in doc and cost.usd_inr_url in doc
