"""Every result figure quoted in the README and ARCHITECTURE is written in docs/TEST-RESULTS.md.

TEST-RESULTS is the one source of measured numbers. A line that talks about results (passes, cost,
latency, tool calls, ...) may only quote a percentage, a fraction or a time in seconds that the
results file also carries, unit included.
"""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "docs" / "TEST-RESULTS.md"
DOCUMENTS = ("README.md", "docs/ARCHITECTURE.md")

RESULT_LINE = re.compile(r"pass|baseline|p50|p95|median|accura|success|cost|USD|\$|latency|tool calls", re.I)
FIGURE = re.compile(r"\b\d+(?:\.\d+)?\s?%|\b\d+/\d+\b|\b\d+\.\d+\s?s\b")


def unsourced(document: str, results: str) -> list[str]:
    source = results.replace(" ", "")
    missing: list[str] = []
    in_code = False
    for line in document.splitlines():
        if line.lstrip().startswith("```"):
            in_code = not in_code
            continue
        if in_code or not RESULT_LINE.search(line):
            continue
        for figure in FIGURE.findall(re.sub(r"https?://\S+", "", line)):
            if figure.replace(" ", "") not in source:
                missing.append(figure)
    return missing


def test_every_result_figure_in_the_documents_is_in_test_results() -> None:
    results = RESULTS.read_text(encoding="utf-8")
    for name in DOCUMENTS:
        text = (ROOT / name).read_text(encoding="utf-8")
        assert unsourced(text, results) == [], name


def test_a_time_quoted_with_its_unit_needs_the_unit_in_the_source() -> None:
    line = "Measured three times: 14 to 19 tool calls, 38.5 to 43.1 s."
    assert unsourced(line, "In seconds: 38.5, 40.3 and 43.1.") == ["43.1 s"]
    assert unsourced(line, "Wall time: 38.5 s, 40.3 s and 43.1 s.") == []
