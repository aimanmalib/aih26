"""Link-preview card (web/og.jpg) captured from the real page after a real run.

Usage: uv run python -m scripts.og_card <page-url> <output.jpg>

It opens the page at 1200 x 600, checks the Shree Forgings example invoice with whatever model the page is
wired to, waits for the decision, and captures the top of the page: the headline and the gate line with the
invoice slip where the run left it. Nothing is drawn by hand. The card must stay under 300 KB, otherwise
WhatsApp shows the link without a picture.
"""

from __future__ import annotations

import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

WIDTH, HEIGHT = 1200, 600
MAX_BYTES = 300_000


def main(url: str, out: Path) -> None:
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_context(
            viewport={"width": WIDTH, "height": HEIGHT}, color_scheme="light"
        ).new_page()
        page.goto(url)
        page.wait_for_selector("body[data-ready='1']")
        page.get_by_role("button", name="Shree Forgings").click()
        page.get_by_role("button", name="Check invoice").click()
        page.wait_for_selector("#result:not([hidden])", timeout=120_000)
        page.evaluate("window.scrollTo(0, 0)")
        page.wait_for_timeout(1500)  # let the slip finish its move to the gate
        outcome = page.locator("#line").get_attribute("data-outcome")
        for quality in (85, 75, 65):
            page.screenshot(
                path=str(out),
                type="jpeg",
                quality=quality,
                clip={"x": 0, "y": 0, "width": WIDTH, "height": HEIGHT},
            )
            if out.stat().st_size <= MAX_BYTES:
                break
        browser.close()
    size = out.stat().st_size
    print(f"{out}: {size} bytes, outcome={outcome}")
    if size > MAX_BYTES:
        raise SystemExit(f"card is {size} bytes, over {MAX_BYTES}")


if __name__ == "__main__":
    main(sys.argv[1], Path(sys.argv[2]))
