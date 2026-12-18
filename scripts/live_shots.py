"""One real run pressed on the public page, recorded from the browser, with phone shots and width checks.

Usage: uv run python -m scripts.live_shots <url> <output-folder> [example button name]

Opens the live page in WebKit with the iPhone 13 profile, presses one example button and "Check invoice",
waits for the real model run to finish and prints the page's own result fields (decision, verifier line,
tool calls, seconds, cost) as JSON. It then saves full-page shots (light and dark) and checks, at iPhone 13
and at 320 px, that nothing is wider than the screen after scrolling to the bottom. One model run per call:
it costs what one page visitor's run costs.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from playwright.sync_api import Page, sync_playwright

WIDE = "document.documentElement.scrollWidth <= document.documentElement.clientWidth"


def fields(page: Page) -> dict[str, str]:
    out = {"decision": page.locator("#verdict").inner_text()}
    for key in ("check", "tools", "secs", "cost", "status"):
        out[key] = page.locator(f"#r-{key}").inner_text()
    return out


def fits(page: Page) -> bool:
    page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
    page.wait_for_timeout(300)
    return bool(page.evaluate(WIDE))


def main(url: str, out: Path, example: str) -> None:
    out.mkdir(parents=True, exist_ok=True)
    report: dict[str, object] = {"url": url, "example": example}
    with sync_playwright() as p:
        browser = p.webkit.launch()
        phone = dict(p.devices["iPhone 13"])
        page = browser.new_context(color_scheme="light", **phone).new_page()
        page.goto(url)
        page.wait_for_selector("body[data-ready='1']")
        page.screenshot(path=str(out / "live-iphone13-light-idle.png"))
        page.get_by_role("button", name=example).click()
        page.get_by_role("button", name="Check invoice").click()
        page.wait_for_selector("#result:not([hidden])", timeout=240_000)
        page.wait_for_timeout(1300)
        report["result"] = fields(page)
        page.screenshot(path=str(out / "live-iphone13-light-result.png"), full_page=True)
        report["iphone13_fits"] = fits(page)
        dark = browser.new_context(color_scheme="dark", **phone).new_page()
        dark.goto(url)
        dark.wait_for_selector("body[data-ready='1']")
        dark.screenshot(path=str(out / "live-iphone13-dark-idle.png"), full_page=True)
        narrow = browser.new_context(viewport={"width": 320, "height": 640}).new_page()
        narrow.goto(url)
        narrow.wait_for_selector("body[data-ready='1']")
        narrow.locator("#faq details summary").first.click()
        report["w320_fits"] = fits(narrow)
        narrow.screenshot(path=str(out / "live-w320-light.png"), full_page=True)
        browser.close()
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main(sys.argv[1], Path(sys.argv[2]), sys.argv[3] if len(sys.argv) > 3 else "Shree Forgings")
