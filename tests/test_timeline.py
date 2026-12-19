"""The build-window sentences name UTC instants inside the official window, never a later date."""

from __future__ import annotations

import re
import shutil
import subprocess
import tomllib
from datetime import UTC, datetime
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
MONTHS = {
    m: i
    for i, m in enumerate(
        [
            "January",
            "February",
            "March",
            "April",
            "May",
            "June",
            "July",
            "August",
            "September",
            "October",
            "November",
            "December",
        ],
        start=1,
    )
}
DATE = re.compile(r"(\d{1,2}) (" + "|".join(MONTHS) + r")(?: (\d{4}))?(?:,? (?:at )?(\d{2}):(\d{2}) UTC)?")


def timeline() -> dict:
    return tomllib.loads((ROOT / "config/verify.toml").read_text(encoding="utf-8"))["timeline"]


def close() -> datetime:
    return datetime.fromisoformat(timeline()["close_utc"].replace("Z", "+00:00"))


def readme_paragraph() -> str:
    text = (ROOT / "README.md").read_text(encoding="utf-8")
    return text.split("## Timeline", 1)[1].split("\n## ", 1)[0]


def qa_answer() -> str:
    text = (ROOT / "docs/QA-JUDGES.md").read_text(encoding="utf-8")
    return text.split("### Which parts did you write", 1)[1].split("\n### ", 1)[0]


def instants(text: str, year: int) -> list[datetime]:
    out = []
    for day, month, yr, hh, mm in DATE.findall(text):
        stamp = (int(yr or year), MONTHS[month], int(day), int(hh or 0), int(mm or 0))
        out.append(datetime(*stamp, tzinfo=UTC))
    return out


@pytest.mark.parametrize("source", [readme_paragraph, qa_answer], ids=["readme", "qa"])
def test_window_sentence_is_in_utc_and_inside_the_window(source) -> None:
    text = " ".join(source().split())
    assert "UTC" in text
    found = instants(text, close().year)
    assert found, "no dates in the build-window sentence"
    assert max(found) <= close(), f"a date after the close: {max(found)}"
    assert close() in found, "the close instant is not stated"


def test_readme_names_the_configured_first_commit() -> None:
    assert timeline()["first_commit"] in readme_paragraph()


@pytest.mark.skipif(shutil.which("git") is None or not (ROOT / ".git").exists(), reason="no git history")
def test_first_commit_time_matches_history() -> None:
    sha = timeline()["first_commit"]
    root = subprocess.run(
        ["git", "-C", str(ROOT), "rev-list", "--max-parents=0", "HEAD"], capture_output=True, text=True
    )
    if root.returncode != 0 or not any(r.startswith(sha) for r in root.stdout.split()):
        pytest.skip("shallow or rewritten clone")
    stamp = subprocess.run(
        ["git", "-C", str(ROOT), "show", "-s", "--format=%cI", sha],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    when = datetime.fromisoformat(stamp).astimezone(UTC).replace(second=0)
    assert when in instants(" ".join(readme_paragraph().split()), close().year)
    assert when < close()
