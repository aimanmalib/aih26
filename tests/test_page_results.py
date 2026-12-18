"""The page's measured tables are copied from docs/TEST-RESULTS.md, never typed into the page."""

from __future__ import annotations

import pytest

from scripts.page_results import TARGET, build, render

SAMPLE = """# Test results

## Runs

Intro line.

| Mode | Passed | Cost (USD) |
|---|---|---|
| Full agent | 8/8 | `0.07` |
| [No tools](x.md) | 5/8 | 0.01 |

These are **eight** runs, not the score card.

## Other
"""


def test_a_section_becomes_its_table_and_caveat() -> None:
    out = build(SAMPLE, ["Runs"])["sections"][0]
    assert out["id"] == "runs"
    assert out["columns"] == ["Mode", "Passed", "Cost (USD)"]
    assert out["rows"] == [["Full agent", "8/8", "0.07"], ["No tools", "5/8", "0.01"]]
    assert out["note"] == "These are eight runs, not the score card."


def test_unit_cost_is_the_measured_range_of_one_column() -> None:
    out = build(SAMPLE, ["Runs"], "Runs", "Cost (USD)")["unit_cost"]
    assert out == {"min": 0.01, "max": 0.07, "runs": 2, "section": "runs"}
    with pytest.raises(ValueError, match="Seconds"):
        build(SAMPLE, ["Runs"], "Runs", "Seconds")


def test_a_missing_section_is_an_error_not_an_empty_table() -> None:
    with pytest.raises(ValueError, match="Nope"):
        build(SAMPLE, ["Nope"])


def test_web_results_json_matches_test_results_md() -> None:
    assert TARGET.read_text(encoding="utf-8") == render(), "run: uv run python -m scripts.page_results"
