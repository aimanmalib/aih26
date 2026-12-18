"""Device frames show screens from real runs: recorded, small, loaded in the page, following dark mode."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import pytest

from tests.test_web_flow import base_url, launch, no_sideways_scroll, pw

__all__ = ["base_url"]  # module-scoped server fixture, shared with the flow tests

WEB = Path(__file__).resolve().parent.parent / "web"
SHOTS = json.loads((WEB / "shots" / "shots.json").read_text())
MAX_BYTES = 150_000


def test_every_framed_screen_is_recorded_small_and_used() -> None:
    page = (WEB / "index.html").read_text()
    used = set(re.findall(r"/shots/([\w-]+\.jpg)", page))
    assert used == set(SHOTS["files"])
    for name, size in SHOTS["files"].items():
        assert (WEB / "shots" / name).stat().st_size == size <= MAX_BYTES
    for device in ("phone", "desktop"):
        assert SHOTS[device]["decision"] and SHOTS[device]["status"]  # taken after a finished run


LOADED = """() => [...document.querySelectorAll('.devices img')].map((i) => ({
  ok: i.complete && i.naturalWidth > 0, src: i.currentSrc, shown: i.getBoundingClientRect().width > 0 }))"""


def frames(page: Any, base_url: str) -> list[dict[str, Any]]:
    page.goto(base_url)
    page.wait_for_selector("body[data-ready='1']")
    page.locator(".devices").scroll_into_view_if_needed()
    page.wait_for_function("[...document.querySelectorAll('.devices img')].every((i) => i.complete)")
    assert page.locator("#address").inner_text() == urlparse(SHOTS["url"]).netloc
    page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
    assert no_sideways_scroll(page)
    return list(page.evaluate(LOADED))


@pytest.mark.parametrize("scheme", ["light", "dark"])
def test_frames_webkit_iphone_13(base_url: str, scheme: str) -> None:
    with pw.sync_playwright() as p:
        browser = launch(p, "webkit")
        page = browser.new_context(**p.devices["iPhone 13"], color_scheme=scheme).new_page()
        imgs = frames(page, base_url)
        assert all(i["ok"] and i["shown"] for i in imgs)
        assert all(f"-{scheme}.jpg" in i["src"] for i in imgs)
        browser.close()


def test_frames_chromium_320(base_url: str) -> None:
    with pw.sync_playwright() as p:
        browser = launch(p, "chromium")
        page = browser.new_page(viewport={"width": 320, "height": 700})
        imgs = frames(page, base_url)
        assert all(i["ok"] and i["shown"] for i in imgs)
        browser.close()
