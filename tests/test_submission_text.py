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


def measured_passes(results: str) -> int:
    """Rows of the first score-card table that name a pass in backticks."""
    block = results.split("<!-- scorecard:begin -->", 1)[1].split("<!-- scorecard:end -->", 1)[0]
    table = block.split("\n\n")
    first = next(t for t in table if t.lstrip().startswith("|"))
    return sum(1 for line in first.splitlines() if re.match(r"\|[^|]*\| `[\w-]+` \|", line))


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
