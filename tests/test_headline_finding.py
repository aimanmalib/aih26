"""The headline finding (rules in code vs. rules off) reads the same in the portal text and the README."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SUBMISSION = ROOT / "docs" / "SUBMISSION.md"
RESULTS = ROOT / "docs" / "TEST-RESULTS.md"
README = ROOT / "README.md"
README_MS = ROOT / "README.ms.md"
FIELD = re.compile(r"<!-- (\w+) begin -->\n(.*?)\n<!-- \1 end -->", re.S)
WORDS_EN = dict(enumerate("zero one two three four five six seven eight nine".split()))
WORDS_MS = dict(enumerate("sifar satu dua tiga empat lima enam tujuh lapan sembilan".split()))
# Word limits of the official portal fields.
LIMITS = {"short": 90, "about": 350}
VERIFIER_CLAUSE = "the verifier did not stop them"


def fields() -> dict[str, str]:
    return dict(FIELD.findall(SUBMISSION.read_text(encoding="utf-8")))


def over_limit_ids(results: str) -> list[str]:
    """Scenario ids the no-checker passes paid over the approval limit, as named in TEST-RESULTS."""
    m = re.search(r"paid the same \w+ invoices over the approval limit \(([^)]*)\)", results)
    assert m, "TEST-RESULTS no longer names the invoices paid over the limit without the checker"
    return re.findall(r"H\d+", m.group(1))


def head(path: Path, n: int = 25) -> str:
    return "\n".join(path.read_text(encoding="utf-8").splitlines()[:n])


def test_portal_fields_fit_their_word_limits() -> None:
    got = fields()
    for name, limit in LIMITS.items():
        assert len(got[name].split()) <= limit, (name, len(got[name].split()))


def test_short_description_states_the_no_checker_finding() -> None:
    n = WORDS_EN[len(over_limit_ids(RESULTS.read_text(encoding="utf-8")))]
    sentence = f"With those rules switched off, the same agents paid {n} invoices over the limit."
    assert sentence in fields()["short"]


def test_about_says_how_the_two_repeat_misses_were_worked_on() -> None:
    about = fields()["about"]
    assert "never tuned on" not in about
    assert "Before the third pass I worked on the two repeat misses" in about
    assert "four new development scenarios" in RESULTS.read_text(encoding="utf-8")


def test_readme_head_states_the_finding_with_the_invoice_ids() -> None:
    results = RESULTS.read_text(encoding="utf-8")
    ids = over_limit_ids(results)
    text = " ".join(head(README).split())
    assert f"{WORDS_EN[len(ids)]} invoices over the limit" in text
    assert all(i in text for i in ids), ids
    if VERIFIER_CLAUSE in text:
        assert VERIFIER_CLAUSE in " ".join(results.split())


def test_readme_ms_head_states_the_same_finding() -> None:
    ids = over_limit_ids(RESULTS.read_text(encoding="utf-8"))
    text = " ".join(head(README_MS).split())
    assert f"{WORDS_MS[len(ids)]} invois melebihi had" in text
    assert all(i in text for i in ids), ids


def test_id_reader_catches_a_changed_list() -> None:
    text = "paid the same two invoices over the approval limit (H26, H29) instead"
    assert over_limit_ids(text) == ["H26", "H29"]
