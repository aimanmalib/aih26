"""Real, public GSTINs against the GSTIN validator.

Every GSTIN Vouch sees in its demo is invented. This file checks the validator against registrations that
four listed Indian companies publish themselves (`tests/data/real_gstins.csv`, one row per state code,
each with the URL of the document that prints it). The validator is not changed for this data: it must accept
every row, read the same state the document prints, and reject every one-character change.
"""

from __future__ import annotations

import csv
import re
from difflib import SequenceMatcher
from pathlib import Path

import pytest

from domains.payables.gstin import ALPHABET, STATES, validate

CSV = Path(__file__).parent / "data" / "real_gstins.csv"
ROWS = list(csv.DictReader(CSV.open(encoding="utf-8")))


def _words(name: str) -> list[str]:
    return re.findall(r"[a-z]+", name.lower().replace("&", " and "))


def _same_state(printed: str, ours: str) -> bool:
    """The documents spell states their own way ("Daman & Diu, Dadra & Nagar Haveli", "LAKSHWADEEEP")."""
    a, b = _words(printed), _words(ours)
    if sorted(set(a)) == sorted(set(b)):
        return True
    return SequenceMatcher(None, "".join(a), "".join(b)).ratio() >= 0.85


def test_the_file_is_real_data_with_a_source_for_every_row() -> None:
    assert len(ROWS) >= 10
    assert len({r["company"] for r in ROWS}) >= 4
    for row in ROWS:
        assert row["source_url"].startswith("https://"), row
        assert row["company"] and row["state_in_document"], row
    assert len({r["gstin"] for r in ROWS}) == len(ROWS)


def test_every_state_code_in_the_validator_is_covered_by_a_real_registration() -> None:
    assert {r["gstin"][:2] for r in ROWS} == set(STATES)


@pytest.mark.parametrize("row", ROWS, ids=[r["gstin"] for r in ROWS])
def test_real_gstin_is_valid_and_reads_the_printed_state(row: dict[str, str]) -> None:
    result = validate(row["gstin"])
    assert result["valid"], result
    assert _same_state(row["state_in_document"], str(result["state"])), (row, result)


def test_one_company_has_one_pan_across_states() -> None:
    pans: dict[str, set[str]] = {}
    for row in ROWS:
        pans.setdefault(row["company"], set()).add(str(validate(row["gstin"])["pan"]))
    assert all(len(p) == 1 for p in pans.values()), pans


@pytest.mark.parametrize("row", ROWS, ids=[r["gstin"] for r in ROWS])
def test_every_one_character_change_is_rejected(row: dict[str, str]) -> None:
    gstin = row["gstin"]
    accepted = [
        mutant
        for i, original in enumerate(gstin)
        for ch in ALPHABET
        if ch != original
        for mutant in [gstin[:i] + ch + gstin[i + 1 :]]
        if validate(mutant)["valid"]
    ]
    assert accepted == []
