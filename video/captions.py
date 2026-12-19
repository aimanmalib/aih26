"""Write the walkthrough video's English captions as a SubRip file, video/demo.en.srt.

    uv run python -m video.captions

The cues are the captions burned into the video: the same chunks of video/skrip.json, timed by the
same narration (video/work/suara/<line>.json, character timings) through video/compose.py's plan of
video/edit.json. The file is for players and viewers that want captions they can switch on, resize or have
read aloud. tests/test_video_captions.py checks the tracked file against video/timeline.json and
video/skrip.json, so it runs without the narration files.
"""

from __future__ import annotations

import sys
from pathlib import Path

from video import compose

HERE = Path(__file__).resolve().parent
OUT = HERE / "demo.en.srt"


def stamp(seconds: float) -> str:
    """SubRip time, HH:MM:SS,mmm."""
    ms = round(seconds * 1000)
    h, ms = divmod(ms, 3_600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def srt(cues: list[tuple[float, float, str]]) -> str:
    """Numbered SubRip blocks, one per cue, separated by a blank line."""
    blocks = [f"{n}\n{stamp(a)} --> {stamp(b)}\n{text}\n" for n, (a, b, text) in enumerate(cues, 1)]
    return "\n".join(blocks)


def cues(beats: list[compose.Beat]) -> list[tuple[float, float, str]]:
    """Every burned-in caption chunk in playing order."""
    return [c for beat in beats for line in beat.lines for c in line.captions]


def main() -> int:
    beats = compose.plan(compose._load(HERE / "edit.json"), compose._load(HERE / "skrip.json"))
    found = cues(beats)
    OUT.write_text(srt(found), encoding="utf-8")
    print(f"{OUT.relative_to(HERE.parent)}: {len(found)} cues, last ends {found[-1][1]:.2f} s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
