"""The walkthrough video's edit: caption timing, overlay tracks, score figures and script/edit agreement."""

from __future__ import annotations

import json
import re
from pathlib import Path

from video import compose

ROOT = Path(__file__).resolve().parent.parent


def _alignment(text: str, step: float = 0.1) -> dict[str, list[object]]:
    chars = list(text)
    return {
        "characters": chars,
        "character_start_times_seconds": [i * step for i in range(len(chars))],
        "character_end_times_seconds": [(i + 1) * step for i in range(len(chars))],
    }


def test_word_times_follow_the_characters() -> None:
    words = compose.word_times(_alignment("ab cd"))
    assert words == [(0.0, 0.2), (0.30000000000000004, 0.5)]


def test_captions_break_after_sentences_and_cover_the_line() -> None:
    text = "Held. The bank details changed by email, and nobody called back to confirm."
    spoken = compose.word_times(_alignment(text))
    chunks = compose.caption_chunks(text, spoken, 7, 9.0)
    assert [c[2] for c in chunks][0] == "Held. The bank details changed by email,"
    assert " ".join(c[2] for c in chunks) == text
    assert chunks[0][0] == 0.0 and chunks[-1][1] == 9.0
    assert all(a[1] == b[0] for a, b in zip(chunks, chunks[1:], strict=False))


def test_captions_map_by_position_when_the_spoken_words_differ() -> None:
    chunks = compose.caption_chunks("one two three four", [(0.0, 1.0), (1.0, 2.0)], 2, 3.0)
    assert [c[2] for c in chunks] == ["one two", "three four"]
    assert chunks[1][0] == 1.0


def test_track_fills_gaps_with_a_blank_and_lasts_the_whole_video() -> None:
    lines = compose.track([(1.0, 2.0, "a.png"), (3.0, 4.5, "b.png")], 6.0).splitlines()
    durations = [float(x.split()[1]) for x in lines if x.startswith("duration")]
    assert lines[1] == "file blank.png" and "file a.png" in lines and lines[-1] == "file blank.png"
    assert abs(sum(durations) - 6.0) < 1e-6


def test_score_rows_quote_the_score_card() -> None:
    edit = json.loads((ROOT / "video" / "edit.json").read_text(encoding="utf-8"))
    rows = compose.score_rows(edit["cards"])
    assert rows.count("<tr>") == len(edit["cards"]["score_rows"])
    figures = re.findall(r'class="n">([^<]+)<', rows)
    assert figures and all(re.fullmatch(r"\d+/\d+((, \d+/\d+)* and \d+/\d+)?", f) for f in figures)


def test_every_voice_line_is_placed_once_in_the_edit() -> None:
    edit = json.loads((ROOT / "video" / "edit.json").read_text(encoding="utf-8"))
    script = json.loads((ROOT / "video" / "skrip.json").read_text(encoding="utf-8"))
    placed = [ln["id"] for beat in edit["beats"] for ln in beat["lines"]]
    assert sorted(placed) == sorted(b["id"] for b in script["baris"])
    for beat in edit["beats"]:
        assert ("card" in beat) != ("take" in beat)
        if "take" in beat:
            assert beat["badge"] in {"live", "fast"} and "badge_" + beat["badge"] in edit["cards"]


# Which narration lines each README domain row points at. Seconds come from video/timeline.json, so a recut
# of the video that moves a line turns this test red until the README links are regenerated.
README_VIDEO_LINES = {
    "Guardrails": ["open", "verify"],
    "Human-in-the-loop verification": ["verify", "kaveri3"],
    "Observability": ["open", "kaveri2"],
    "Evaluation harness": ["score"],
}


def test_readme_video_links_land_on_the_named_lines() -> None:
    timeline = json.loads((ROOT / "video" / "timeline.json").read_text(encoding="utf-8"))
    server = (ROOT / "config" / "server.toml").read_text(encoding="utf-8")
    url = re.search(r'^video_url\s*=\s*"([^"]+)"', server, re.M).group(1)
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    for row, ids in README_VIDEO_LINES.items():
        line = next(ln for ln in readme.splitlines() if ln.startswith(f"| {row} |"))
        cell = line.rstrip(" |").rsplit("|", 1)[1]
        expected = []
        for line_id in ids:
            sec = compose.link_second(timeline, line_id)
            expected.append(f"[{sec // 60}:{sec % 60:02d}]({url}?t={sec})")
        assert cell.strip() == ", ".join(expected), row


def test_link_second_never_lands_in_the_previous_beat() -> None:
    timeline = [
        {"beat": "a", "start": 0.0, "seconds": 6.59, "lines": [{"id": "x", "start": 0.4, "seconds": 5.0}]},
        {
            "beat": "b",
            "start": 6.59,
            "seconds": 40.0,
            "lines": [
                {"id": "y", "start": 6.89, "seconds": 5.0},
                {"id": "z", "start": 42.59, "seconds": 5.0},
            ],
        },
    ]
    assert compose.link_second(timeline, "y") == 7
    assert compose.link_second(timeline, "z") == 42
