"""The video's caption file (video/demo.en.srt): well-formed SubRip, timed inside the video's own timeline,
and the same words as the narration script. Runs on the tracked files only (no narration audio needed)."""

from __future__ import annotations

import json
import re
from pathlib import Path

from video import captions

ROOT = Path(__file__).resolve().parent.parent
SRT = ROOT / "video" / "demo.en.srt"
STAMP = re.compile(r"^(\d{2}):(\d{2}):(\d{2}),(\d{3}) --> (\d{2}):(\d{2}):(\d{2}),(\d{3})$")
SLACK = 0.011  # video/timeline.json rounds to 1/100 s


def _seconds(h: str, m: str, s: str, ms: str) -> float:
    return int(h) * 3600 + int(m) * 60 + int(s) + int(ms) / 1000


def _parse(text: str) -> list[tuple[int, float, float, str]]:
    out = []
    for block in text.strip().split("\n\n"):
        number, timing, *words = block.split("\n")
        hit = STAMP.match(timing)
        assert hit, f"bad timing line: {timing!r}"
        g = hit.groups()
        out.append((int(number), _seconds(*g[:4]), _seconds(*g[4:]), " ".join(words)))
    return out


def _lines() -> list[dict[str, object]]:
    return [ln for beat in json.loads((ROOT / "video" / "timeline.json").read_text()) for ln in beat["lines"]]


def test_stamp_and_block_format() -> None:
    assert captions.stamp(0.4) == "00:00:00,400"
    assert captions.stamp(3661.2345) == "01:01:01,234"
    assert captions.srt([(0.0, 1.5, "a b"), (1.5, 2.0, "c")]) == (
        "1\n00:00:00,000 --> 00:00:01,500\na b\n\n2\n00:00:01,500 --> 00:00:02,000\nc\n"
    )


def test_cues_are_numbered_ordered_and_never_overlap() -> None:
    cues = _parse(SRT.read_text(encoding="utf-8"))
    assert [c[0] for c in cues] == list(range(1, len(cues) + 1))
    for (_, a, b, text), nxt in zip(cues, [*cues[1:], None], strict=True):
        assert a < b and text
        if nxt:
            assert b <= nxt[1], f"cue ending {b} runs into the next one at {nxt[1]}"


def test_every_cue_sits_inside_its_narration_line_and_the_video() -> None:
    cues = _parse(SRT.read_text(encoding="utf-8"))
    length = json.loads((ROOT / "video" / "JANA.json").read_text())["ukur"]["tempoh_video"]
    spans = [(float(ln["start"]), float(ln["start"]) + float(ln["seconds"])) for ln in _lines()]  # type: ignore[arg-type]
    for _, a, b, text in cues:
        assert 0 <= a and b <= length, f"{text!r} is outside the {length} s video"
        assert any(s - SLACK <= a and b <= e + SLACK for s, e in spans), (
            f"{text!r} ({a}-{b}) is between voice lines"
        )


def test_captions_say_the_script_line_by_line() -> None:
    cues = _parse(SRT.read_text(encoding="utf-8"))
    script = json.loads((ROOT / "video" / "skrip.json").read_text())["baris"]
    lines = _lines()
    assert [ln["id"] for ln in lines] == [b["id"] for b in script]
    for ln, said in zip(lines, script, strict=True):
        s, e = float(ln["start"]), float(ln["start"]) + float(ln["seconds"])  # type: ignore[arg-type]
        inside = [c[3] for c in cues if s - SLACK <= c[1] and c[2] <= e + SLACK]
        assert " ".join(inside) == said["sari"], ln["id"]
