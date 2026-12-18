"""docs/QA-JUDGES.md: code references land on their lines, answers stay short, fallback links land on runs."""

from __future__ import annotations

import json
import re
from pathlib import Path

from video import compose, tour

ROOT = Path(__file__).resolve().parent.parent
DOC = ROOT / "docs" / "QA-JUDGES.md"
# `path/to/file.py:12` (`text on that line`)
ANCHOR = re.compile(r"`([\w./-]+\.(?:py|toml|js|json)):(\d+)` \(`([^`]+)`\)")
# Narration lines of the walkthrough video that the fallback list in QA-JUDGES points at, in order.
FALLBACK_LINES = ["open", "kaveri1", "score"]


def _questions() -> list[tuple[str, str]]:
    text = DOC.read_text(encoding="utf-8")
    section = text.split("## Questions and answers", 1)[1].split("\n## ", 1)[0]
    parts = re.split(r"^### (.+)$", section, flags=re.M)[1:]
    return list(zip(parts[::2], parts[1::2], strict=True))


def anchor_problems(text: str, root: Path) -> list[str]:
    problems = []
    for path, line, want in ANCHOR.findall(text):
        f = root / path
        if not f.is_file():
            problems.append(f"{path}: no such file")
            continue
        lines = f.read_text(encoding="utf-8").splitlines()
        n = int(line)
        if n > len(lines) or want not in lines[n - 1]:
            problems.append(f"{path}:{line} does not contain {want!r}")
    return problems


def test_every_code_reference_lands_on_its_line() -> None:
    text = DOC.read_text(encoding="utf-8")
    assert len(ANCHOR.findall(text)) >= 20
    assert anchor_problems(text, ROOT) == []


def test_anchor_check_turns_red_when_code_moves(tmp_path: Path) -> None:
    (tmp_path / "a.py").write_text("x = 1\ndef check():\n    pass\n", encoding="utf-8")
    assert anchor_problems("`a.py:2` (`def check`)", tmp_path) == []
    assert anchor_problems("`a.py:1` (`def check`)", tmp_path)
    assert anchor_problems("`a.py:9` (`def check`)", tmp_path)
    assert anchor_problems("`b.py:1` (`x`)", tmp_path)


def test_fifteen_questions_with_two_sentence_answers_and_a_place_to_look() -> None:
    questions = _questions()
    assert len(questions) >= 15
    for title, body in questions:
        answer, _, look = body.partition("\nLook:")
        sentences = re.findall(r"[.!?](?=\s|$)", " ".join(answer.split()))
        assert 1 <= len(sentences) <= 2, title
        assert ANCHOR.search(look) or "](" in look, title


def test_fallback_links_land_on_the_recorded_runs() -> None:
    timeline = json.loads((ROOT / "video" / "timeline.json").read_text(encoding="utf-8"))
    server = (ROOT / "config" / "server.toml").read_text(encoding="utf-8")
    url = re.search(r'^video_url\s*=\s*"([^"]+)"', server, re.M).group(1)
    section = DOC.read_text(encoding="utf-8").split("## If the live page fails", 1)[1].split("\n## ", 1)[0]
    found = re.findall(r"\[(\d+):(\d\d)\]\(([^)?]+)\?t=(\d+)\)", section)
    want = [compose.link_second(timeline, line_id) for line_id in FALLBACK_LINES]
    assert [int(t) for *_, t in found] == want
    for minute, sec, link, t in found:
        assert link == url and int(minute) * 60 + int(sec) == int(t)


def test_tour_stops_name_real_lines_and_last_about_five_minutes() -> None:
    data = tour.load()
    stops = data["stops"]
    for stop in stops:
        lines = (ROOT / stop["file"]).read_text(encoding="utf-8").splitlines()
        first, last = stop["lines"]
        assert 1 <= first <= last <= len(lines), stop["file"]
        assert last - first + 1 <= data["max_lines"], stop["file"]
        assert stop["find"] in "\n".join(lines[first - 1 : last]), stop["file"]
        assert stop["caption"].strip()
    total = sum(s["seconds"] for s in stops)
    assert 240 <= total <= 360
