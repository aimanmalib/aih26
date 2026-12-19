"""The page's measured tables are copied from docs/TEST-RESULTS.md, never typed into the page."""

from __future__ import annotations

import json

import pytest

from api.settings import CostSection, load_server_config
from scripts.page_results import TARGET, build, i18n_keys, render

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
    assert [c["text"] for c in out["columns"]] == ["Mode", "Passed", "Cost (USD)"]
    assert out["columns"][2]["msg"] == "proof.col.cost-usd"
    assert out["rows"][0] == [
        {"text": "Full agent", "msg": "proof.row.full-agent"},
        {"text": "8/8", "num": True},
        {"text": "0.07", "num": True},
    ]
    assert out["rows"][1][0]["text"] == "No tools"
    assert out["note"] == {"text": "These are eight runs, not the score card.", "msg": "proof.note.runs"}


def test_unit_cost_is_the_measured_range_of_one_column() -> None:
    out = build(SAMPLE, ["Runs"], "Runs", "Cost (USD)")["unit_cost"]
    assert out == {"min": 0.01, "max": 0.07, "runs": 2, "section": "runs", "min_inr": None, "max_inr": None}
    with pytest.raises(ValueError, match="Seconds"):
        build(SAMPLE, ["Runs"], "Runs", "Seconds")


def test_a_missing_section_is_an_error_not_an_empty_table() -> None:
    with pytest.raises(ValueError, match="Nope"):
        build(SAMPLE, ["Nope"])


def test_web_results_json_matches_test_results_md() -> None:
    assert TARGET.read_text(encoding="utf-8") == render(), "run: uv run python -m scripts.page_results"


def test_every_word_on_the_page_tables_is_in_english_and_malay() -> None:
    """Column heads, row labels, word cells and captions carry keys; en = the source text, ms = Malay."""
    keys = i18n_keys(json.loads(render()))
    assert keys, "no keys"
    i18n = TARGET.parent / "i18n"
    en = json.loads((i18n / "en.json").read_text(encoding="utf-8"))
    ms = json.loads((i18n / "ms.json").read_text(encoding="utf-8"))
    stale = {k: v for k, v in keys.items() if en.get(k) != v}
    assert not stale, (
        f"en.json must hold the TEST-RESULTS text for these keys (and ms.json a translation): {stale}"
    )
    assert not [k for k in keys if not ms.get(k)], "ms.json is missing keys"


def test_two_texts_on_one_key_are_refused() -> None:
    clash = "## T\n\n| A | B | C |\n|---|---|---|\n| x | pay | Pay |\n"
    with pytest.raises(ValueError, match="proof.cell.pay"):
        i18n_keys(build(clash, ["T"]))


CARD = """## Card

| Configuration | Pass | Passed | Slow-tail seconds | Cost per task (USD, median) | Runs at once |
|---|---|---|---|---|---|
| Crew | `c-1` | 3/4 | 50.5 | 0.250 | 8 |
| Crew | `c-2` | 4/4 | 80.0 | 0.300 | 20 |
| Solo | `s-1` | 4/4 | 20.0 | 0.100 | 8 |

Caveat.
"""
FX = CostSection(
    usd_inr=90.0,
    usd_inr_date="2026-01-02",
    usd_inr_source="TESTBANK",
    usd_inr_url="https://example.test/",
    quote_rows={"crew": "Crew", "single": "Solo"},
    scale_passes=["c-1", "c-2"],
)


def test_rupees_on_the_page_are_the_measured_usd_times_the_configured_rate() -> None:
    out = build(CARD, ["Card"], "Card", "Cost per task (USD, median)", FX)
    assert out["fx"] == {
        "usd_inr": 90.0,
        "date": "2026-01-02",
        "source": "TESTBANK",
        "url": "https://example.test/",
    }
    assert (out["unit_cost"]["min_inr"], out["unit_cost"]["max_inr"]) == (9.0, 27.0)
    assert out["quotes"] == {
        "crew": {"min": 0.25, "max": 0.3, "min_inr": 22.5, "max_inr": 27.0},
        "single": {"min": 0.1, "max": 0.1, "min_inr": 9.0, "max_inr": 9.0},
    }
    assert out["scale"] == [{"runs_at_once": 8, "p95": 50.5}, {"runs_at_once": 20, "p95": 80.0}]
    # a mutant rate moves every rupee figure
    other = build(
        CARD, ["Card"], "Card", "Cost per task (USD, median)", FX.model_copy(update={"usd_inr": 80.0})
    )
    assert other["quotes"]["crew"]["min_inr"] == 20.0


def test_a_quoted_row_or_pass_that_is_not_in_the_table_is_an_error() -> None:
    with pytest.raises(ValueError, match="Nobody"):
        build(CARD, ["Card"], "", "", FX.model_copy(update={"quote_rows": {"crew": "Nobody"}}))
    with pytest.raises(ValueError, match="c-9"):
        build(CARD, ["Card"], "", "", FX.model_copy(update={"scale_passes": ["c-1", "c-9"]}))


def test_the_page_quotes_rows_and_passes_that_the_live_results_contain() -> None:
    out = json.loads(render())
    cost = load_server_config().cost
    assert cost is not None and out["fx"]["usd_inr"] == cost.usd_inr
    assert set(out["quotes"]) == set(cost.quote_rows) and len(out["scale"]) == 2
    assert out["unit_cost"]["min_inr"] == round(out["unit_cost"]["min"] * cost.usd_inr, 2)


def test_a_section_with_two_tables_shows_only_the_first() -> None:
    md = (
        "## Two\n\nIntro.\n\n| A | B |\n|---|---|\n| x | 1 |\n\nMiddle.\n\n"
        "| C | D | E |\n|---|---|---|\n| y | 2 | 3 |\n\nThe closing line.\n"
    )
    out = build(md, ["Two"])["sections"][0]
    assert [c["text"] for c in out["columns"]] == ["A", "B"]
    assert [[c["text"] for c in r] for r in out["rows"]] == [["x", "1"]]
    assert out["note"]["text"] == "The closing line."


def test_the_published_json_has_no_field_named_key() -> None:
    """A generated i18n id under a field called "key" reads to secret scanners as an API key
    (a "365 days" cell did). The page's message ids travel in "msg" instead."""

    def fields(node: object) -> set[str]:
        if isinstance(node, dict):
            return set(node) | {f for v in node.values() for f in fields(v)}
        if isinstance(node, list):
            return {f for v in node for f in fields(v)}
        return set()

    assert "key" not in fields(json.loads(render()))
