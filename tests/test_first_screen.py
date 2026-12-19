"""The first screen on a phone gets a judge to the invoice box in one tap (Q6).

On an iPhone 13 (390 x 664) the headline and lede fill the screen and the invoice box starts far below it.
Either the box or one primary button that jumps to it must sit inside that first screen, in English and
Bahasa Melayu, in light and dark, with nothing scrolling sideways at 390 or 320 px.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from tests.test_web_flow import base_url, launch, no_sideways_scroll, pw  # noqa: F401  (fixture)

I18N = Path(__file__).resolve().parent.parent / "web" / "i18n"

INPUT_IN_VIEW = "document.querySelector('#input').getBoundingClientRect().top < innerHeight"
RUN_IN_VIEW = "document.querySelector('#run').getBoundingClientRect().bottom <= innerHeight"

BOX = """() => {
  const r = (s) => { const e = document.querySelector(s); if (!e) return null;
    const b = e.getBoundingClientRect(); return b.width > 0 && b.height > 0 ? [b.top, b.bottom] : null; };
  return {h: innerHeight, input: r('#input'), go: r('#go')};
}"""


def reachable_in_first_screen(page: Any) -> str:
    """Return which element answers the first screen: 'input', 'go', or '' when neither is inside it."""
    box = page.evaluate(BOX)
    if box["input"] and box["input"][0] < box["h"]:
        return "input"
    if box["go"] and 0 <= box["go"][0] and box["go"][1] <= box["h"]:
        return "go"
    return ""


def test_the_button_text_lives_in_both_language_files() -> None:
    en = json.loads((I18N / "en.json").read_text(encoding="utf-8"))
    ms = json.loads((I18N / "ms.json").read_text(encoding="utf-8"))
    assert en.get("hero.go") and ms.get("hero.go") and en["hero.go"] != ms["hero.go"]


def test_iphone_13_first_screen_reaches_the_invoice_box(base_url: str) -> None:  # noqa: F811
    with pw.sync_playwright() as p:
        browser = launch(p, "webkit")
        for scheme in ("light", "dark"):
            context = browser.new_context(color_scheme=scheme, **p.devices["iPhone 13"])
            page = context.new_page()
            errors: list[str] = []
            page.on("pageerror", lambda e, seen=errors: seen.append(str(e)))
            page.goto(base_url)
            page.wait_for_selector("body[data-ready='1']")
            assert page.viewport_size == {"width": 390, "height": 664}
            found = reachable_in_first_screen(page)
            assert found, "neither the invoice box nor a button to it is in the first 390 x 664 screen"
            if found == "go":
                go = page.locator("#go")
                assert go.inner_text().strip() == json.loads((I18N / "en.json").read_text())["hero.go"]
                go.tap()
                page.wait_for_function(INPUT_IN_VIEW)
                page.wait_for_function(RUN_IN_VIEW)
            no_sideways_scroll(page)
            assert errors == []
            context.close()
        browser.close()


def test_bahasa_melayu_and_320_px_keep_the_way_in(base_url: str) -> None:  # noqa: F811
    ms = json.loads((I18N / "ms.json").read_text(encoding="utf-8"))
    with pw.sync_playwright() as p:
        browser = launch(p, "webkit")
        page = browser.new_page(viewport={"width": 320, "height": 568})
        page.goto(base_url)
        page.wait_for_selector("body[data-ready='1']")
        page.locator("#lang").click()
        # The switch fetches ms.json, so wait for the label rather than read it at once (CI raced this).
        page.wait_for_function(
            "want => document.getElementById('go').innerText.trim() === want",
            arg=ms["hero.go"],
            timeout=10000,
        )
        assert page.locator("#go").inner_text().strip() == ms["hero.go"]
        no_sideways_scroll(page)
        page.locator("#go").click()
        page.wait_for_function(INPUT_IN_VIEW)
        no_sideways_scroll(page)
        browser.close()


def test_a_desk_screen_shows_one_primary_button(base_url: str) -> None:  # noqa: F811
    """At a desk the box sits beside the headline already, so the jump button stays out of the way."""
    with pw.sync_playwright() as p:
        browser = launch(p, "chromium")
        page = browser.new_page(viewport={"width": 1280, "height": 900})
        page.goto(base_url)
        page.wait_for_selector("body[data-ready='1']")
        assert not page.locator("#go").is_visible()
        browser.close()
