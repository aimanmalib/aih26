"""The page's measured tables are copied from docs/TEST-RESULTS.md, never typed into the page."""

from __future__ import annotations

import json

import pytest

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
    assert out["columns"][2]["key"] == "proof.col.cost-usd"
    assert out["rows"][0] == [
        {"text": "Full agent", "key": "proof.row.full-agent"},
        {"text": "8/8", "num": True},
        {"text": "0.07", "num": True},
    ]
    assert out["rows"][1][0]["text"] == "No tools"
    assert out["note"] == {"text": "These are eight runs, not the score card.", "key": "proof.note.runs"}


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
