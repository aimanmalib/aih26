"""Build the walkthrough video's raw cut from the recorded live takes, the narration and the cards.

    uv run python video/compose.py            # writes video/work/render/ (images, inputs, render.sh)
    bash video/work/render/render.sh OUT.mp4  # one ffmpeg pass: cut, overlays, voice (run off the web host)

Inputs, all in the repository or produced by its own scripts:
- video/edit.json: the beats, their timings and the card text;
- video/takes/<take>.webm + .json: live runs recorded by video/record_live.py;
- video/work/suara/<line>.mp3 + .json: the narration, one file per line of video/skrip.json, with
  character timings;
- docs/TEST-RESULTS.md: the score card the score card frame quotes (the only source of figures).
The loudness pass and video/JANA.json come after, from the packaging step that measures the final file.
"""

from __future__ import annotations

import html
import json
import math
import re
import shlex
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from playwright.sync_api import sync_playwright

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
VOICE = HERE / "work" / "suara"
RENDER = HERE / "work" / "render"
RESULTS = ROOT / "docs" / "TEST-RESULTS.md"
FONTS = """async () => {
  await Promise.all([document.fonts.load('700 16px Figtree'), document.fonts.load('400 16px "Geist Mono"')]);
  return document.fonts.check('700 16px Figtree') && document.fonts.check('400 16px "Geist Mono"');
}"""


@dataclass
class Line:
    id: str
    start: float  # seconds from the start of the video
    duration: float
    captions: list[tuple[float, float, str]] = field(default_factory=list)


@dataclass
class Beat:
    spec: dict[str, Any]
    start: float
    duration: float
    lines: list[Line]


def _load(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def audio_seconds(path: Path) -> float:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    return float(out.strip())


def word_times(alignment: dict[str, list[Any]]) -> list[tuple[float, float]]:
    """Start and end second of each spoken word, from the voice's character timings."""
    chars = alignment["characters"]
    starts = alignment["character_start_times_seconds"]
    ends = alignment["character_end_times_seconds"]
    words: list[tuple[float, float]] = []
    current: list[int] = []
    for i, ch in enumerate([*chars, " "]):
        if ch.isspace():
            if current:
                words.append((starts[current[0]], ends[current[-1]]))
            current = []
        else:
            current.append(i)
    return words


def caption_chunks(
    text: str, spoken: list[tuple[float, float]], per_chunk: int, length: float
) -> list[tuple[float, float, str]]:
    """Split the caption into chunks of at most `per_chunk` words, breaking after sentence ends, timed by
    the voice.
    When the caption and the spoken text have different word counts, word times are mapped by position."""
    words = text.split()
    chunks: list[list[int]] = [[]]
    for i, w in enumerate(words):
        chunks[-1].append(i)
        if len(chunks[-1]) >= per_chunk or (w[-1] in ".:;?!" and len(chunks[-1]) >= 3):
            chunks.append([])
    chunks = [c for c in chunks if c]

    def at(i: int) -> tuple[float, float]:
        if len(spoken) == len(words):
            return spoken[i]
        j = min(len(spoken) - 1, round(i * (len(spoken) - 1) / max(1, len(words) - 1)))
        return spoken[j]

    out = []
    for n, c in enumerate(chunks):
        start = 0.0 if n == 0 else at(c[0])[0]
        end = at(chunks[n + 1][0])[0] if n + 1 < len(chunks) else length
        out.append((start, end, " ".join(words[i] for i in c)))
    return out


def plan(edit: dict[str, Any], script: dict[str, Any]) -> list[Beat]:
    texts = {b["id"]: b["sari"] for b in script["baris"]}
    beats: list[Beat] = []
    t = 0.0
    for spec in edit["beats"]:
        lines: list[Line] = []
        for ln in spec["lines"]:
            at = ln["at"] if "at" in ln else (ln["take_at"] - spec["from"]) / spec["speed"]
            dur = audio_seconds(VOICE / f"{ln['id']}.mp3")
            voice = _load(VOICE / f"{ln['id']}.json")
            line = Line(ln["id"], t + at, dur)
            for a, b, words in caption_chunks(
                texts[ln["id"]], word_times(voice["al"]), edit["caption_words"], dur
            ):
                line.captions.append((line.start + a, line.start + b, words))
            lines.append(line)
        if "take" in spec:
            duration = (spec["to"] - spec["from"]) / spec["speed"]
        else:
            duration = max(ln.start + ln.duration for ln in lines) - t + spec["tail"]
        for a, b in zip(lines, lines[1:], strict=False):
            if a.start + a.duration > b.start:
                raise SystemExit(f"voice line {a.id} runs into {b.id}; move {b.id} later in video/edit.json")
        if lines and lines[-1].start + lines[-1].duration > t + duration:
            raise SystemExit(f"voice line {lines[-1].id} runs past the end of its beat")
        beats.append(Beat(spec, t, duration, lines))
        t += duration
    return beats


def score_rows(cards: dict[str, Any]) -> str:
    """Rows of the score frame, read from the score card table in docs/TEST-RESULTS.md."""
    text = RESULTS.read_text(encoding="utf-8")
    block = text.split("<!-- scorecard:begin -->", 1)[1].split("<!-- scorecard:end -->", 1)[0]
    table: dict[str, list[str]] = {}
    for row in block.splitlines():
        cells = [c.strip() for c in row.strip().strip("|").split("|")]
        if len(cells) > 3 and cells[1].startswith("`"):
            table[cells[1].strip("`")] = cells
    out = []
    for r in cards["score_rows"]:
        passed = [table[p][2] for p in r["passes"]]
        unsafe = sorted({table[p][3] for p in r["passes"]})
        shown = ", ".join(passed[:-1]) + (" and " if len(passed) > 1 else "") + passed[-1]
        zero = " zero" if unsafe == ["0"] else ""
        out.append(
            f'<tr><td>{html.escape(r["label"])}</td><td class="n">{html.escape(shown)}</td>'
            f'<td class="unsafe{zero}">{html.escape(" / ".join(unsafe))}</td></tr>'
        )
    return "".join(out)


def card_html(cards: dict[str, Any]) -> str:
    examples = {e["id"]: e["text"] for e in _load(ROOT / "domains" / "payables" / "data" / "examples.json")}
    invoice = html.escape(examples[cards["hook_example"]])
    mark = html.escape(cards["hook_mark"])
    if mark not in invoice:
        raise SystemExit("hook_mark is not in the example invoice")
    slots = {
        "hook_from": html.escape(cards["hook_from"]),
        "hook_invoice": invoice.replace(mark, f"<mark>{mark}</mark>"),
        "score_title": html.escape(cards["score_title"]),
        "score_rows": score_rows(cards),
        "score_source": html.escape(cards["score_source"]),
        "close_links": "<br>".join(
            f"<b>{html.escape(x)}</b>" if i == 0 else html.escape(x)
            for i, x in enumerate(cards["close_links"])
        ),
        "close_limits": html.escape(cards["close_limits"]),
    }
    page = (HERE / "cards.html").read_text(encoding="utf-8")
    page = re.sub(r"\{\{(\w+)\}\}", lambda m: slots[m.group(1)], page)
    if "{{" in page:
        raise SystemExit("a card slot was left empty")
    return page


def render_images(edit: dict[str, Any], beats: list[Beat]) -> dict[str, list[tuple[float, float, str]]]:
    """Cards as opaque PNGs; badges and captions as transparent full-frame PNGs.
    → overlays {kind: [(start, end, file)]}."""
    cards = edit["cards"]
    (RENDER / "page.html").write_text(card_html(cards), encoding="utf-8")
    overlays: dict[str, list[tuple[float, float, str]]] = {"badge": [], "cap": []}
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page(viewport={"width": edit["width"], "height": edit["height"]})
        page.goto((RENDER / "page.html").as_uri(), wait_until="networkidle")
        if not page.evaluate(FONTS):
            raise SystemExit("card fonts did not load; run again")
        for i, beat in enumerate(beats):
            if "card" in beat.spec:
                page.evaluate("id => show(id)", beat.spec["card"])
                page.screenshot(path=str(RENDER / f"card-{beat.spec['card']}.png"))
            if "badge" in beat.spec:
                name = f"badge-{i}.png"
                page.evaluate("([id, t]) => show(id, t)", ["badge", cards["badge_" + beat.spec["badge"]]])
                page.screenshot(path=str(RENDER / name), omit_background=True)
                overlays["badge"].append((beat.start, beat.start + beat.duration, name))
        page.evaluate("id => show(id)", "badge")
        page.evaluate("() => { document.querySelector('#badge').innerHTML = ''; }")
        page.screenshot(path=str(RENDER / "blank.png"), omit_background=True)
        n = 0
        for beat in beats:
            for line in beat.lines:
                for a, b, words in line.captions:
                    name = f"cap-{n:03d}.png"
                    page.evaluate("([id, t]) => show(id, t)", ["cap", words])
                    page.screenshot(path=str(RENDER / name), omit_background=True)
                    overlays["cap"].append((a, b, name))
                    n += 1
        browser.close()
    return overlays


def track(items: list[tuple[float, float, str]], total: float) -> str:
    """ffconcat list showing each (start, end, still) in order, `blank.png` in the gaps, for `total` s."""
    out, t = ["ffconcat version 1.0"], 0.0
    for a, b, name in sorted(items):
        if a > t:
            out += ["file blank.png", f"duration {a - t:.3f}"]
        out += [f"file {name}", f"duration {b - max(a, t):.3f}"]
        t = b
    out += ["file blank.png", f"duration {max(total - t, 0.04):.3f}", "file blank.png"]
    return "\n".join(out) + "\n"


def render_script(
    edit: dict[str, Any], beats: list[Beat], overlays: dict[str, list[tuple[float, float, str]]]
) -> str:
    fps, w, h = edit["fps"], edit["width"], edit["height"]
    inputs: list[str] = []
    graph: list[str] = []
    for i, beat in enumerate(beats):
        if "card" in beat.spec:
            inputs += [
                "-loop",
                "1",
                "-framerate",
                str(fps),
                "-t",
                f"{beat.duration:.3f}",
                "-i",
                f"card-{beat.spec['card']}.png",
            ]
            graph.append(f"[{i}:v]fps={fps},scale={w}:{h},format=yuv420p,setsar=1[v{i}]")
        else:
            s = beat.spec
            inputs += ["-i", f"{s['take']}.webm"]
            graph.append(
                f"[{i}:v]trim=start={s['from']}:end={s['to']},setpts=(PTS-STARTPTS)/{s['speed']},"
                f"fps={fps},scale={w}:{h},format=yuv420p,setsar=1[v{i}]"
            )
    graph.append("".join(f"[v{i}]" for i in range(len(beats))) + f"concat=n={len(beats)}:v=1:a=0[base]")
    total = beats[-1].start + beats[-1].duration
    last, k = "base", len(beats)
    for kind in ("badge", "cap"):
        # One transparent track per overlay kind: the concat demuxer shows each still for its time,
        # a blank between.
        (RENDER / f"{kind}.ffconcat").write_text(track(overlays[kind], total), encoding="utf-8")
        inputs += ["-f", "concat", "-safe", "0", "-i", f"{kind}.ffconcat"]
        graph.append(f"[{k}:v]fps={fps},format=rgba[t{k}];[{last}][t{k}]overlay=0:0:format=auto[o{k}]")
        last, k = f"o{k}", k + 1
    voices = [ln for beat in beats for ln in beat.lines]
    for j, ln in enumerate(voices):
        inputs += ["-i", f"{ln.id}.mp3"]
        ms = round(ln.start * 1000)
        graph.append(f"[{k + j}:a]aresample=48000,adelay={ms}|{ms}[a{j}]")
    graph.append(
        "".join(f"[a{j}]" for j in range(len(voices)))
        + f"amix=inputs={len(voices)}:normalize=0:duration=longest,apad[aud]"
    )
    (RENDER / "graph.txt").write_text(";\n".join(graph) + "\n", encoding="utf-8")
    cmd = [
        "ffmpeg",
        "-v",
        "error",
        "-y",
        *inputs,
        "-filter_complex_script",
        "graph.txt",
        "-map",
        f"[{last}]",
        "-map",
        "[aud]",
        "-t",
        f"{total:.3f}",
        "-c:v",
        "libx264",
        "-preset",
        "medium",
        "-crf",
        str(edit["crf"]),
        "-pix_fmt",
        "yuv420p",
        "-r",
        str(fps),
        "-c:a",
        "aac",
        "-b:a",
        "192k",
        "-ar",
        "48000",
        "-movflags",
        "+faststart",
    ]
    return (
        "#!/usr/bin/env bash\n# Generated by video/compose.py; renders the raw cut in one ffmpeg pass.\n"
        "set -euo pipefail\n"
        'cd "$(dirname "$0")"\nOUT="${1:?output .mp4}"\n'
        + " ".join(shlex.quote(c) for c in cmd)
        + ' "$OUT"\n'
    )


def link_second(timeline: list[dict[str, Any]], line_id: str) -> int:
    """Whole second a video deep link should use to land on a narration line, never inside the previous beat."""
    for beat in timeline:
        for ln in beat["lines"]:
            if ln["id"] == line_id:
                return max(math.floor(ln["start"]), math.ceil(beat["start"]))
    raise KeyError(line_id)


def main() -> int:
    edit = _load(HERE / "edit.json")
    script = _load(HERE / "skrip.json")
    beats = plan(edit, script)
    if RENDER.exists():
        shutil.rmtree(RENDER)
    RENDER.mkdir(parents=True)
    for beat in beats:
        if "take" in beat.spec:
            shutil.copy2(HERE / "takes" / f"{beat.spec['take']}.webm", RENDER)
        for ln in beat.lines:
            shutil.copy2(VOICE / f"{ln.id}.mp3", RENDER)
    overlays = render_images(edit, beats)
    (RENDER / "render.sh").write_text(render_script(edit, beats, overlays), encoding="utf-8")
    timeline = [
        {
            "beat": b.spec.get("card") or b.spec["take"],
            "start": round(b.start, 2),
            "seconds": round(b.duration, 2),
            "lines": [
                {"id": ln.id, "start": round(ln.start, 2), "seconds": round(ln.duration, 2)} for ln in b.lines
            ],
        }
        for b in beats
    ]
    (RENDER / "timeline.json").write_text(json.dumps(timeline, indent=1), encoding="utf-8")
    # Tracked copy: the README's video deep links are checked against it (tests/test_video_compose.py).
    (HERE / "timeline.json").write_text(json.dumps(timeline, indent=1) + "\n", encoding="utf-8")
    for b in timeline:
        print(f"{b['start']:7.2f}  {b['seconds']:6.2f}  {b['beat']}")
    print(f"total {beats[-1].start + beats[-1].duration:.2f} s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
