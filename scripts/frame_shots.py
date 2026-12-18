"""Screens for the device frames on the page, taken from real runs pressed on the live page.

Usage: uv run python -m scripts.frame_shots <url> <output-folder> [example button name]

Two real model runs (one on the iPhone 13 profile in WebKit, one on a 1280 x 800 desktop window in WebKit).
After each run the same page is captured in light and then dark colour scheme, so both pictures show the
same run. The phone shot shows the decision card; the desktop shot shows the form beside the agents' trace.
Each picture is saved as JPEG and the quality is lowered until it is at most MAX_BYTES. A manifest
(shots.json) records the run fields the page showed, the time and the file sizes.
"""

from __future__ import annotations

import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from playwright.sync_api import Page, sync_playwright

MAX_BYTES = 150_000
QUALITIES = (78, 70, 62, 55, 48, 40)
RESULT_NEAR_TOP = (
    "window.scrollTo(0, document.querySelector('#result').getBoundingClientRect().top + scrollY - 72)"
)


def run_example(page: Page, url: str, example: str) -> dict[str, str]:
    page.goto(url)
    page.wait_for_selector("body[data-ready='1']")
    page.get_by_role("button", name=example).click()
    page.get_by_role("button", name="Check invoice").click()
    page.wait_for_selector("#result:not([hidden])", timeout=240_000)
    page.wait_for_timeout(1500)
    out = {"decision": page.locator("#verdict").inner_text()}
    for key in ("check", "tools", "secs", "cost", "status"):
        out[key] = page.locator(f"#r-{key}").inner_text()
    return out


def save(page: Page, path: Path) -> int:
    for q in QUALITIES:
        page.screenshot(path=str(path), type="jpeg", quality=q)
        size = path.stat().st_size
        if size <= MAX_BYTES:
            return size
    raise SystemExit(f"{path.name} stays above {MAX_BYTES} bytes")


def both_schemes(page: Page, out: Path, stem: str, sizes: dict[str, int]) -> None:
    for scheme in ("light", "dark"):
        page.emulate_media(color_scheme=scheme)  # type: ignore[arg-type]
        page.wait_for_timeout(400)
        name = f"{stem}-{scheme}.jpg"
        sizes[name] = save(page, out / name)


def main(url: str, out: Path, example: str) -> None:
    out.mkdir(parents=True, exist_ok=True)
    report: dict[str, Any] = {
        "url": url,
        "example": example,
        "taken": datetime.now(UTC).isoformat(timespec="seconds"),
    }
    sizes: dict[str, int] = {}
    with sync_playwright() as p:
        browser = p.webkit.launch()
        # iPhone 13 profile; scale 2 keeps the file small and still sharp in the frame.
        phone = browser.new_context(**{**p.devices["iPhone 13"], "device_scale_factor": 2}).new_page()
        report["phone"] = run_example(phone, url, example)
        phone.evaluate(
            "window.scrollTo(0, document.querySelector('#result').getBoundingClientRect().top + scrollY - 72)"
        )
        both_schemes(phone, out, "phone", sizes)
        desk = browser.new_context(
            viewport={"width": 1280, "height": 800}, device_scale_factor=1.25
        ).new_page()
        report["desktop"] = run_example(desk, url, example)
        desk.evaluate("window.scrollTo(0, document.querySelector('.work').offsetTop - 8)")
        both_schemes(desk, out, "desktop", sizes)
        browser.close()
    report["files"] = sizes
    (out / "shots.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main(sys.argv[1], Path(sys.argv[2]), sys.argv[3] if len(sys.argv) > 3 else "Shree Forgings")
