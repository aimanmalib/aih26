"""Render the code tour: one frame per stop in video/tour.json, from the repository's files as they are now.

    uv run python -m video.tour               # writes video/work/tour/ (frames, list.txt, render.sh)
    bash video/work/tour/render.sh OUT.mp4    # one ffmpeg pass joins the frames (run off the web host)

Colours and fonts come from the page's own tokens in web/style.css, so the tour looks like the product.
The caption is part of each frame; there is no voice.
"""

from __future__ import annotations

import html
import json
import re
import shlex
import shutil
import sys
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
OUT = HERE / "work" / "tour"
TOKENS = ("paper", "ink", "ink-2", "rule", "signal", "signal-soft", "display", "mono")
FONTS = """async () => {
  await Promise.all([document.fonts.load('600 16px Figtree'), document.fonts.load('400 16px "Geist Mono"')]);
  return document.fonts.check('600 16px Figtree') && document.fonts.check('400 16px "Geist Mono"');
}"""


def load() -> dict[str, Any]:
    data: dict[str, Any] = json.loads((HERE / "tour.json").read_text(encoding="utf-8"))
    return data


def tokens() -> dict[str, str]:
    """The light-scheme values of the page's custom properties (the first :root block of web/style.css)."""
    css = (ROOT / "web" / "style.css").read_text(encoding="utf-8")
    root = css.split("}", 1)[0]
    found = dict(re.findall(r"--([\w-]+):\s*([^;]+);", root))
    return {k: found[k].strip() for k in TOKENS}


def frame_html(stop: dict[str, Any], index: int, total: int, size: tuple[int, int]) -> str:
    t = tokens()
    first, last = stop["lines"]
    lines = (ROOT / stop["file"]).read_text(encoding="utf-8").splitlines()[first - 1 : last]
    # Drop the indent all shown lines share, so deep code starts at the left edge.
    indent = min((len(x) - len(x.lstrip()) for x in lines if x.strip()), default=0)
    lines = [x[indent:] for x in lines]
    rows = []
    for n, text in enumerate(lines, start=first):
        mark = " class=hit" if stop["find"] in text else ""
        rows.append(f"<li{mark}><b>{n}</b><code>{html.escape(text) or ' '}</code></li>")
    # Line height from the longest stop allowed (tour.json max_lines), so every stop sets code at one size.
    line_px = 720 // int(load()["max_lines"])
    logo = (ROOT / "web" / "logo.svg").read_text(encoding="utf-8")
    w, h = size
    return f"""<!doctype html><html><head><meta charset=utf-8>
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Figtree:wght@400..800&family=Geist+Mono:wght@400..600&display=block">
<style>
*{{box-sizing:border-box;margin:0}}
body{{width:{w}px;height:{h}px;background:{t["paper"]};color:{t["ink"]};font-family:{t["display"]};
 display:grid;grid-template-rows:auto 1fr auto;padding:40px 72px 48px}}
header{{display:flex;align-items:center;gap:20px;padding-bottom:24px;border-bottom:2px solid {t["rule"]}}}
header svg{{width:44px;height:44px}}
header h1{{font-size:28px;font-weight:700}}
header .path{{margin-left:auto;font-family:{t["mono"]};font-size:24px;color:{t["ink-2"]}}}
header .step{{font-size:22px;color:{t["ink-2"]};min-width:150px;text-align:right}}
ol{{list-style:none;padding:24px 0;align-self:center;font-family:{t["mono"]};
 font-size:{round(line_px * 0.72)}px}}
li{{display:grid;grid-template-columns:72px 1fr;line-height:{line_px}px;
 border-left:6px solid transparent;padding-left:12px}}
li b{{font-weight:400;color:{t["ink-2"]};text-align:right;padding-right:24px}}
li code{{font:inherit;white-space:pre}}
li.hit{{background:{t["signal-soft"]};border-left-color:{t["signal"]}}}
p{{font-size:38px;line-height:1.3;font-weight:600;max-width:1600px;padding-top:28px;
 border-top:2px solid {t["rule"]}}}
</style></head><body>
<header>{logo}<h1>Vouch code tour</h1><span class=path>{html.escape(stop["file"])}</span>
<span class=step>stop {index} of {total}</span></header>
<ol>{"".join(rows)}</ol>
<p>{html.escape(stop["caption"])}</p>
</body></html>"""


def render_frames(data: dict[str, Any]) -> list[Path]:
    from playwright.sync_api import sync_playwright

    size = (data["width"], data["height"])
    shutil.rmtree(OUT, ignore_errors=True)
    OUT.mkdir(parents=True)
    paths = []
    stops = data["stops"]
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": size[0], "height": size[1]})
        for i, stop in enumerate(stops, start=1):
            page.set_content(frame_html(stop, i, len(stops), size), wait_until="networkidle")
            if not page.evaluate(FONTS):
                raise SystemExit("tour: fonts did not load; the frames would use fallback fonts")
            path = OUT / f"stop-{i:02d}.png"
            page.screenshot(path=str(path))
            paths.append(path)
        browser.close()
    return paths


def concat_list(data: dict[str, Any], frames: list[Path]) -> str:
    """ffmpeg concat list: each frame for its stop's seconds; the last frame repeated so its time counts."""
    out = []
    for path, stop in zip(frames, data["stops"], strict=True):
        out += [f"file {shlex.quote(path.name)}", f"duration {stop['seconds']}"]
    out.append(f"file {shlex.quote(frames[-1].name)}")
    return "\n".join(out) + "\n"


RENDER = """#!/usr/bin/env bash
# Joins the code-tour frames into one MP4. Usage: bash render.sh OUT.mp4
set -euo pipefail
cd "$(dirname "$0")"
ffmpeg -y -loglevel error -f concat -safe 0 -i list.txt -vf "fps=30,format=yuv420p" -t {seconds} \\
  -c:v libx264 -preset medium -crf 20 -tune stillimage -movflags +faststart "$1"
"""


def main() -> int:
    data = load()
    frames = render_frames(data)
    (OUT / "list.txt").write_text(concat_list(data, frames), encoding="utf-8")
    seconds = sum(s["seconds"] for s in data["stops"])
    # -t cuts the repeated last frame, which the concat demuxer would otherwise show for its duration again.
    (OUT / "render.sh").write_text(RENDER.replace("{seconds}", str(seconds)), encoding="utf-8")
    print(f"tour: {len(frames)} frames, {seconds} s, in {OUT.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
