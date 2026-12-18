"""Screenshots of the page after one scripted run: iPhone 13 (WebKit) and desktop (Chromium), light and dark.

Usage: uv run python -m scripts.shots <output-folder>
The model is scripted (tests/scripted.py), so the shots need no key; they show the real page and the real API.
"""

from __future__ import annotations

import sys
import threading
import time
from pathlib import Path

import uvicorn
from playwright.sync_api import sync_playwright

from api.app import create_app
from api.limits import RateLimiter
from api.settings import load_server_config
from engine.config import load_config
from engine.memory import MemoryStore
from tests.scripted import scripted_clients


def main(out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    off = MemoryStore(load_config().memory.model_copy(update={"enabled": False}))
    app = create_app(
        load_server_config(), load_config(), scripted_clients, RateLimiter(1000, 1000), memory=off
    )  # type: ignore[arg-type]
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=8765, log_level="warning"))
    threading.Thread(target=server.run, daemon=True).start()
    while not server.started:
        time.sleep(0.05)
    with sync_playwright() as p:
        for engine, device in (("webkit", "iPhone 13"), ("chromium", None)):
            browser = getattr(p, engine).launch()
            for scheme in ("light", "dark"):
                opts = dict(p.devices[device]) if device else {"viewport": {"width": 1440, "height": 1000}}
                page = browser.new_context(color_scheme=scheme, **opts).new_page()
                page.goto("http://127.0.0.1:8765/")
                page.wait_for_selector("body[data-ready='1']")
                name = "iphone13" if device else "desktop"
                page.screenshot(path=str(out / f"{name}-{scheme}-idle.png"))
                page.get_by_role("button", name="Shree Forgings").click()
                page.get_by_role("button", name="Check invoice").click()
                page.wait_for_selector("#result:not([hidden])")
                page.wait_for_timeout(1300)
                page.screenshot(path=str(out / f"{name}-{scheme}-result.png"), full_page=True)
                # The measured tables and the FAQ (first question open), each as its own picture.
                page.locator("#faq details summary").first.click()
                page.locator(".proof").screenshot(path=str(out / f"{name}-{scheme}-measured.png"))
                page.locator(".faq-wrap").screenshot(path=str(out / f"{name}-{scheme}-faq.png"))
                # The verifier rejects the Sharma Auto decision twice in the script, so a person takes over.
                page.get_by_role("button", name="Sharma Auto").click()
                page.get_by_role("button", name="Check invoice").click()
                page.wait_for_selector("#result[data-kind='ask']:not([hidden])")
                page.wait_for_timeout(1300)
                page.screenshot(path=str(out / f"{name}-{scheme}-person.png"), full_page=True)
            browser.close()
    server.should_exit = True


if __name__ == "__main__":
    main(Path(sys.argv[1]))
