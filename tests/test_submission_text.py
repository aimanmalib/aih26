"""The portal text in docs/SUBMISSION.md stays true to the code, the page text and the score card."""

from __future__ import annotations

import json
import re
from pathlib import Path

from domains.payables.tools import build_registry, load_world

ROOT = Path(__file__).resolve().parent.parent
SUBMISSION = ROOT / "docs" / "SUBMISSION.md"
RESULTS = ROOT / "docs" / "TEST-RESULTS.md"
EN = ROOT / "web" / "i18n" / "en.json"
_NUMBER_WORDS = "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen"
WORDS = dict(enumerate(_NUMBER_WORDS.split()))
FIELD = re.compile(r"<!-- (\w+) begin -->\n(.*?)\n<!-- \1 end -->", re.S)


def fields(text: str) -> dict[str, str]:
    return dict(FIELD.findall(text))


def tool_count_words(text: str) -> set[str]:
    """Number words written right before 'payables tools' or 'typed payables tools'."""
    return set(re.findall(r"\b(\w+) (?:typed )?payables tools\b", text))


def pass_count_words(text: str) -> set[str]:
    return set(re.findall(r"\b(\w+) measured passes\b", text))


def score_table(results: str) -> str:
    """The first table of the score card: one row per measured pass on all 32 invoices."""
    block = results.split("<!-- scorecard:begin -->", 1)[1].split("<!-- scorecard:end -->", 1)[0]
    return next(t for t in block.split("\n\n") if t.lstrip().startswith("|"))


def measured_passes(results: str) -> int:
    """Rows of the first score-card table that name a pass in backticks."""
    return sum(1 for line in score_table(results).splitlines() if re.match(r"\|[^|]*\| `[\w-]+` \|", line))


def test_every_field_is_present_and_filled() -> None:
    got = fields(SUBMISSION.read_text(encoding="utf-8"))
    assert set(got) == {"tagline", "short", "about", "problem", "architecture", "setup", "video", "test"}
    assert all(v.strip() for v in got.values())


def test_tool_count_matches_registry() -> None:
    n = len(build_registry(load_world()).names())
    words = tool_count_words(SUBMISSION.read_text(encoding="utf-8"))
    assert words == {WORDS[n]}, (words, n)


def test_tool_count_check_catches_a_wrong_number() -> None:
    assert tool_count_words("runs them with eleven payables tools") == {"eleven"}


def test_pass_count_matches_score_card() -> None:
    n = measured_passes(RESULTS.read_text(encoding="utf-8"))
    assert pass_count_words(SUBMISSION.read_text(encoding="utf-8")) == {WORDS[n]}, n


def test_every_score_is_in_test_results() -> None:
    text = SUBMISSION.read_text(encoding="utf-8")
    results = RESULTS.read_text(encoding="utf-8")
    for got, total in re.findall(r"\b(\d+) of (\d+)\b", text):
        assert f"{got}/{total}" in results or f"{got} of {total}" in results, f"{got} of {total}"


def test_quoted_checkbox_label_is_the_page_text() -> None:
    label = json.loads(EN.read_text(encoding="utf-8"))["tool.off.get_purchase_order"]
    assert f'Tick "{label}"' in fields(SUBMISSION.read_text(encoding="utf-8"))["test"]


def crew_memory_scores(results: str) -> list[str]:
    """Scores of the crew-memory-* rows of the score card, in table order."""
    return re.findall(r"\| `crew-memory-\d+` \| (\d+/\d+) \|", score_table(results))


def crew_sentence_scores(text: str) -> list[str]:
    """Scores in the sentence 'passed A of N in two passes and B of N in a third'."""
    m = re.search(r"passed (\d+) of (\d+) in two passes and (\d+) of (\d+) in a third", text)
    assert m, "crew sentence not found"
    a, n, b, m2 = m.groups()
    return [f"{a}/{n}", f"{a}/{n}", f"{b}/{m2}"]


def test_crew_sentence_matches_crew_memory_rows() -> None:
    rows = crew_memory_scores(RESULTS.read_text(encoding="utf-8"))
    said = crew_sentence_scores(SUBMISSION.read_text(encoding="utf-8"))
    assert sorted(said) == sorted(rows), (said, rows)


def test_crew_sentence_check_catches_a_score_from_another_pass() -> None:
    rows = crew_memory_scores(RESULTS.read_text(encoding="utf-8"))
    wrong = crew_sentence_scores("passed 30 of 32 in two passes and 31 of 32 in a third")
    assert sorted(wrong) != sorted(rows)
