"""Record real runs on the live demo page for the walkthrough video.

Each take opens the public page in Chromium at 1920x1080, presses one example invoice, optionally switches
a tool off, presses "Check invoice" and waits for the real result. The browser's own screen recording is
kept as `video/takes/<take>.webm`, with `video/takes/<take>.json` holding the moments (seconds from the
start of the recording) that the edit cuts on. Nothing here is staged: the run goes through the live API
and the model.

    uv run python video/record_live.py https://vouch.sasateguh.com shree kaveri-po-off

A presenter token in AIH26_PRESENTER_TOKEN (optional) is added to the page's own /api/ requests only, so
the takes do not use up the per-visitor run limit.
"""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import Page, sync_playwright

HERE = Path(__file__).resolve().parent
TAKES = json.loads((HERE / "takes.json").read_text(encoding="utf-8"))
OUT = HERE / "takes"
FOLLOW = """() => {
  const last = document.querySelector('#steps > li:last-child');
  if (!last) return;
  const r = last.getBoundingClientRect();
  if (r.bottom > innerHeight * 0.95) scrollBy({top: r.bottom - innerHeight * 0.88, behavior: 'smooth'});
}"""

FONTS = """async () => {
  await Promise.all([document.fonts.load('700 16px Figtree'), document.fonts.load('400 16px "Geist Mono"')]);
  return document.fonts.check('700 16px Figtree') && document.fonts.check('400 16px "Geist Mono"');
}"""


def _mark(marks: dict[str, float], start: float, name: str) -> None:
    marks[name] = round(time.monotonic() - start, 2)


def _run_take(page: Page, take: dict, start: float) -> dict[str, float]:
    marks: dict[str, float] = {}
    page.wait_for_selector("#examples .chip")
    page.wait_for_timeout(take["settle_ms"])
    _mark(marks, start, "loaded")
    page.get_by_role("button", name=take["example"], exact=True).click()
    _mark(marks, start, "example")
    page.wait_for_timeout(take["pause_ms"])
    for tool in take.get("tool_off", []):
        page.locator(f'#tool-switch input[value="{tool}"]').check()
        _mark(marks, start, "tool_off")
        page.wait_for_timeout(take["pause_ms"])
    page.locator("#run").click()
    _mark(marks, start, "run")
    page.wait_for_selector("#steps li", timeout=take["timeout_ms"])
    _mark(marks, start, "first_step")
    # The camera follows the newest step, as a visitor scrolling along would; the run itself is untouched.
    deadline = time.monotonic() + take["timeout_ms"] / 1000
    while not page.locator("#result:not([hidden])").count():
        if time.monotonic() > deadline:
            raise SystemExit("no result within the take's timeout")
        page.evaluate(FOLLOW)
        page.wait_for_timeout(take["follow_ms"])
    _mark(marks, start, "result")
    page.evaluate(
        "() => document.querySelector('#result').scrollIntoView({block: 'center', behavior: 'smooth'})"
    )
    page.wait_for_timeout(take["hold_ms"])
    _mark(marks, start, "end")
    return marks


def main(argv: list[str]) -> int:
    base, names = argv[0], argv[1:]
    OUT.mkdir(exist_ok=True)
    token = os.environ.get("AIH26_PRESENTER_TOKEN", "")
    size = {"width": TAKES["width"], "height": TAKES["height"]}
    # The page is laid out at a laptop width and zoomed up to fill a 1080p frame, so text stays sharp.
    zoom = TAKES["width"] / TAKES["layout_width"]
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        for name in names:
            take = TAKES["takes"][name]
            ctx = browser.new_context(
                viewport=size,
                record_video_dir=str(OUT / "raw"),
                record_video_size=size,
                color_scheme=take.get("color_scheme", "light"),
            )
            if token:
                # Only the demo's own API sees the presenter header; fonts and other third-party
                # requests never get it.
                ctx.route(
                    base + "/api/**",
                    lambda route: route.continue_(
                        headers={**route.request.headers, TAKES["presenter_header"]: token}
                    ),
                )
            page = ctx.new_page()
            page.add_init_script(
                "document.addEventListener('DOMContentLoaded', () => {"
                f" document.documentElement.style.zoom = '{zoom}'; }});"
            )
            start = time.monotonic()
            fonts = False
            for _ in range(TAKES["font_tries"]):
                page.goto(base + "/", wait_until="networkidle")
                try:
                    fonts = page.evaluate(FONTS)
                except PlaywrightError:  # a font request dropped; load the page again
                    fonts = False
                if fonts:
                    break
            marks = _run_take(page, take, start)
            text = {
                "verdict": page.locator("#verdict").inner_text(),
                "detail": page.locator("#r-detail").inner_text(),
                "steps": page.locator("#steps li").all_inner_texts(),
            }
            video = page.video
            ctx.close()
            if video is None:
                raise SystemExit("no recording for " + name)
            Path(video.path()).replace(OUT / f"{name}.webm")
            (OUT / f"{name}.json").write_text(
                json.dumps({"marks": marks, "page": text}, indent=1), encoding="utf-8"
            )
            print(name, "fonts" if fonts else "FALLBACK FONTS", marks, text["verdict"])
        browser.close()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
