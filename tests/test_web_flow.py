"""Browser flow on the real page: pick an example, run it, watch the trace, read the decision.

Runs in Chromium (desktop and 320 px wide) and WebKit (iPhone 13). The model is scripted, so no key or
network is needed. Without installed browsers the test is skipped locally and fails in CI (CI=1), so the
gate never passes on a skip.
"""

from __future__ import annotations

import os
import socket
import threading
import time
from collections.abc import Iterator
from typing import Any

import pytest
import uvicorn

from api.app import create_app
from api.limits import RateLimiter
from api.settings import load_server_config
from engine.config import load_config
from tests.scripted import scripted_clients

pw = pytest.importorskip("playwright.sync_api")


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


@pytest.fixture(scope="module")
def base_url() -> Iterator[str]:
    port = free_port()
    app = create_app(load_server_config(), load_config(), scripted_clients, RateLimiter(1000, 1000))  # type: ignore[arg-type]
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(100):
        if server.started:
            break
        time.sleep(0.05)
    yield f"http://127.0.0.1:{port}"
    server.should_exit = True
    thread.join(5)


def launch(p: Any, name: str) -> Any:
    try:
        return getattr(p, name).launch()
    except Exception as err:  # browsers not installed on this machine
        if os.environ.get("CI"):
            raise
        pytest.skip(f"{name} not available: {err}")


WIDEST = """() => {
  const w = document.documentElement.clientWidth;
  if (document.documentElement.scrollWidth <= w) return "";
  const all = [...document.querySelectorAll("body *")];
  const over = all.filter((el) => el.getBoundingClientRect().right > w + 1);
  return over.slice(0, 5).map((el) => el.tagName + "." + el.className).join(", ") || "unknown";
}"""


def no_sideways_scroll(page: Any) -> bool:
    culprit = page.evaluate(WIDEST)
    assert culprit == "", f"page scrolls sideways; wider than the viewport: {culprit}"
    return True


def run_flow(page: Any, base_url: str) -> None:
    page.goto(base_url)
    page.wait_for_selector("body[data-ready='1']")
    assert no_sideways_scroll(page)
    page.get_by_role("button", name="Shree Forgings").click()
    assert "SF/1187" in page.locator("#input").input_value()
    page.get_by_role("button", name="Check invoice").click()
    page.wait_for_selector("#result:not([hidden])", timeout=15000)
    assert page.locator("#verdict").inner_text().startswith("Hold")
    card = page.locator("#verdict").inner_text() + "\n".join(page.locator("#evidence li").all_inner_texts())
    assert "**" not in card, card
    assert page.locator("#evidence li").first.inner_text().startswith("Supplier: V-117")
    assert page.locator("#steps .step.k-tool").count() == 3
    assert page.locator("#line").get_attribute("data-outcome") == "hold"
    assert page.locator("#r-tools").inner_text() == "3"
    assert no_sideways_scroll(page)
    page.locator("#steps details").first.locator("summary").click()
    assert no_sideways_scroll(page)
    page.get_by_role("button", name="Bahasa Melayu").click()
    page.wait_for_function("document.documentElement.lang === 'ms'")
    assert page.locator("#run").inner_text() == "Semak invois"
    assert page.locator("#verdict").inner_text().startswith("Tahan")
    verbs = page.locator("#steps .step .verb").all_inner_texts()
    assert "berfikir" in verbs and "memanggil" in verbs, verbs
    assert not {"thinks", "calls", "finished"} & set(verbs), verbs
    assert page.locator("#r-status").inner_text() == "Status larian: selesai"


def test_pay_decision_keeps_the_reason_on_its_own_line(base_url: str) -> None:
    """A bare "Decision: PAY" must not borrow the first evidence line as its reason."""
    with pw.sync_playwright() as p:
        browser = launch(p, "chromium")
        page = browser.new_page(viewport={"width": 1280, "height": 900})
        page.goto(base_url)
        page.wait_for_selector("body[data-ready='1']")
        page.get_by_role("button", name="Kaveri Bearings").click()
        page.get_by_role("button", name="Check invoice").click()
        page.wait_for_selector("#result:not([hidden])", timeout=15000)
        assert page.locator("#verdict").inner_text() == "Pay"
        assert page.locator("#evidence li").first.inner_text().startswith("Supplier V-122")
        assert page.locator("#line").get_attribute("data-outcome") == "pay"
        browser.close()


@pytest.mark.parametrize("width", [1280, 320])
def test_flow_chromium(base_url: str, width: int) -> None:
    with pw.sync_playwright() as p:
        browser = launch(p, "chromium")
        page = browser.new_page(viewport={"width": width, "height": 900})
        errors: list[str] = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        run_flow(page, base_url)
        assert errors == []
        browser.close()


def test_flow_webkit_iphone_13(base_url: str) -> None:
    with pw.sync_playwright() as p:
        browser = launch(p, "webkit")
        context = browser.new_context(**p.devices["iPhone 13"])
        page = context.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        run_flow(page, base_url)
        out = os.environ.get("AUTOPILOT_BUKTI_DIR")
        if out:
            page.screenshot(path=os.path.join(out, "aih26-t3a-iphone13.png"), full_page=True)
        assert errors == []
        browser.close()
