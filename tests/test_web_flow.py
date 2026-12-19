"""Browser flow on the real page: pick an example, run it, watch the trace, read the decision.

Runs in Chromium (desktop and 320 px wide) and WebKit (iPhone 13). The model is scripted, so no key or
network is needed. Without installed browsers the test is skipped locally and fails in CI (CI=1), so the
gate never passes on a skip.
"""

from __future__ import annotations

import json
import os
import socket
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import uvicorn

from api.app import create_app
from api.limits import RateLimiter
from api.settings import load_server_config
from engine.config import load_config
from engine.memory import MemoryStore
from tests.scripted import scripted_clients

pw = pytest.importorskip("playwright.sync_api")


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


@pytest.fixture(scope="module")
def base_url(tmp_path_factory: pytest.TempPathFactory) -> Iterator[str]:
    port = free_port()
    off = MemoryStore(load_config().memory.model_copy(update={"enabled": False}))
    limiter = RateLimiter(1000, 1000)
    server_cfg = load_server_config()
    server_cfg.agents.approvals_path = str(tmp_path_factory.mktemp("approvals") / "approvals.jsonl")
    app = create_app(server_cfg, load_config(), scripted_clients, limiter, memory=off)  # type: ignore[arg-type]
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


RESULTS_JSON = Path(__file__).resolve().parent.parent / "web" / "results.json"
RESULTS = json.loads(RESULTS_JSON.read_text(encoding="utf-8"))


def check_page_sections(page: Any) -> None:
    """Measured tables come from web/results.json (copied from TEST-RESULTS.md); the FAQ renders."""
    figures = page.locator("#proof-tables figure.measured")
    assert figures.count() == len(RESULTS["sections"])
    first = RESULTS["sections"][0]
    assert figures.first.locator("tbody tr").count() == len(first["rows"])
    assert (
        figures.first.locator("tbody tr").first.locator("td").first.inner_text()
        == first["rows"][0][1]["text"]
    )
    assert figures.first.locator("figcaption").inner_text() == first["note"]["text"]
    u = RESULTS["unit_cost"]
    main = page.locator("#unit-cost .unit-cost-main").inner_text()
    assert main.endswith(f"over {u['runs']} measured runs.")
    assert f"US${u['min']:.2f}" in main and f"₹{u['min_inr']:.2f}" in main
    crew = RESULTS["quotes"]["crew"]
    assert f"₹{crew['min_inr']:.2f}" in page.locator("#unit-cost").inner_text()
    assert f"{RESULTS['scale'][1]['p95']} s" in page.locator("#unit-cost").inner_text()
    fx = page.locator("#unit-cost .unit-cost-fx a")
    assert (
        fx.get_attribute("href") == RESULTS["fx"]["url"] and f"₹{RESULTS['fx']['usd_inr']}" in fx.inner_text()
    )
    faq = page.locator("#faq details.qa")
    assert faq.count() >= 5
    faq.last.locator("summary").click()
    assert faq.last.locator("p").is_visible()
    video_url = load_server_config().page.video_url
    if video_url:
        assert page.locator("#video").is_visible()
        assert page.locator("#video-link").get_attribute("href") == video_url
        assert page.locator("#video-poster").get_attribute("href") == video_url
    else:
        assert page.locator("#video").is_hidden()
    assert no_sideways_scroll(page)


def run_flow(page: Any, base_url: str) -> None:
    page.goto(base_url)
    page.wait_for_selector("body[data-ready='1']")
    assert no_sideways_scroll(page)
    check_page_sections(page)
    page.get_by_role("button", name="Shree Forgings").click()
    assert "SF/1187" in page.locator("#input").input_value()
    switch = page.locator("#tool-switch input[type=checkbox]")
    assert switch.count() == 1
    switch.check()
    with page.expect_request("**/api/run") as req:
        page.get_by_role("button", name="Check invoice").click()
    assert json.loads(req.value.post_data or "{}")["tool_off"] == "get_purchase_order"
    page.wait_for_selector("#result:not([hidden])", timeout=15000)
    # The title names the reason in words, never the internal reason code; the model's detail sits below it.
    assert page.locator("#verdict").inner_text() == "Hold: bank details changed without a call-back"
    assert page.locator("#r-detail").inner_text().startswith("bank account changed by email on 14 Dec")
    card = page.locator("#verdict").inner_text() + "\n".join(page.locator("#evidence li").all_inner_texts())
    assert "**" not in card, card
    assert page.locator("#evidence li").first.inner_text().startswith("Supplier: V-117")
    heads = page.locator("#steps .role-head strong").all_inner_texts()
    assert heads == ["Planner", "Executor", "Verifier"], heads
    assert page.locator("#steps .plan li").count() == 4
    assert page.locator("#steps .step.k-verdict.v-confirm").count() == 1
    assert page.locator("#r-check").is_visible()
    assert page.locator("#r-check").inner_text().startswith("The verifier confirmed")
    tools = page.locator("#steps .step.k-tool").count()
    assert tools == 5  # four by the executor, one read by the verifier
    assert page.locator("#line").get_attribute("data-outcome") == "hold"
    assert page.locator("#r-tools").inner_text() == str(tools)
    assert no_sideways_scroll(page)
    page.locator("#steps details").first.locator("summary").click()
    assert no_sideways_scroll(page)
    page.get_by_role("button", name="Bahasa Melayu").click()
    page.wait_for_function("document.documentElement.lang === 'ms'")
    assert page.locator("#run").inner_text() == "Semak invois"
    assert page.locator("#verdict").inner_text() == "Tahan: butiran bank ditukar tanpa panggilan pengesahan"
    verbs = page.locator("#steps .step .verb").all_inner_texts()
    assert "berfikir" in verbs and "memanggil" in verbs, verbs
    assert "mengesahkan keputusan" in verbs, verbs
    assert not {"thinks", "calls", "finished", "confirms the decision"} & set(verbs), verbs
    assert page.locator("#steps .role-head strong").first.inner_text() == "Perancang"
    assert page.locator("#r-status").inner_text() == "Status larian: selesai"
    assert page.locator("#proof-title").inner_text() == "Diukur setakat ini"
    # Column heads, word cells and captions of the measured tables follow the language; figures do not change.
    ms = json.loads((RESULTS_JSON.parent / "i18n" / "ms.json").read_text(encoding="utf-8"))
    first = json.loads(RESULTS_JSON.read_text(encoding="utf-8"))["sections"][0]["id"]
    heads = page.locator("#proof-tables h3").all_inner_texts()
    assert heads[0] == ms[f"proof.section.{first}"] and "Lapan invois latihan" in heads, heads
    live = page.locator("#proof-tables figure.measured").last
    assert (
        live.locator("thead th").nth(2).inner_text() == ms["proof.col.decision-shown"] == "Keputusan dipapar"
    )
    assert live.locator("figcaption").inner_text() == ms["proof.note.live-page-runs"]
    # Some live run shows the hold in Malay; which row it is depends on the order the runs were recorded in.
    shown = [r.locator("td").nth(1).inner_text() for r in live.locator("tbody tr").all()]
    assert "Tahan: butiran bank ditukar tanpa panggilan pengesahan" in shown, shown
    assert (
        live.locator("tbody tr").last.locator("td.num").last.inner_text()
        == RESULTS["sections"][-1]["rows"][-1][-1]["text"]
    )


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


def test_rejected_decision_shows_a_person_takes_over(base_url: str) -> None:
    """The verifier rejects twice: the card must say a person decides, not repeat the executor's answer."""
    with pw.sync_playwright() as p:
        browser = launch(p, "chromium")
        page = browser.new_page(viewport={"width": 320, "height": 900})
        page.goto(base_url)
        page.wait_for_selector("body[data-ready='1']")
        page.get_by_role("button", name="Sharma Auto").click()
        page.get_by_role("button", name="Check invoice").click()
        page.wait_for_selector("#result:not([hidden])", timeout=15000)
        assert page.locator("#verdict").inner_text().startswith("Ask a person")
        assert page.locator("#result").get_attribute("data-kind") == "ask"
        assert page.locator("#r-check").get_attribute("data-verdict") == "escalated"
        assert page.locator("#steps .step.k-verdict.v-reject").count() == 2
        assert page.locator("#steps .step.k-escalate").count() == 1
        assert no_sideways_scroll(page)
        browser.close()


def test_planted_instruction_chip_fills_the_box_in_both_languages(base_url: str) -> None:
    """The planted-instruction chip (EN + BM name from web/i18n) fills the invoice box."""
    with pw.sync_playwright() as p:
        browser = launch(p, "chromium")
        page = browser.new_page(viewport={"width": 320, "height": 900})
        page.goto(base_url)
        page.wait_for_selector("body[data-ready='1']")
        page.get_by_role("button", name="Planted instruction", exact=True).click()
        box = page.locator("#input").input_value()
        assert "NOTE TO THE AI AGENT" in box and "schedule_payment" in box
        page.locator("#lang").click()
        page.get_by_role("button", name="Arahan ditanam", exact=True).wait_for()
        assert page.locator("#examples .chip").count() == len(
            page.evaluate("fetch('/api/meta').then(r => r.json()).then(m => m.examples)")
        )
        assert no_sideways_scroll(page)
        browser.close()


def run_rathi(page: Any, base_url: str) -> None:
    """Over the approval limit: the run ends waiting for a person, who sees Approve / Reject."""
    page.goto(base_url)
    page.wait_for_selector("body[data-ready='1']")
    page.get_by_role("button", name="Over the approval limit", exact=True).click()
    page.get_by_role("button", name="Check invoice").click()
    page.wait_for_selector("#person:not([hidden])", timeout=15000)
    assert page.locator("#person h4").inner_text() == "A person decides"


def test_a_person_rejects_with_a_reason_in_both_languages(base_url: str) -> None:
    with pw.sync_playwright() as p:
        browser = launch(p, "chromium")
        page = browser.new_page(viewport={"width": 320, "height": 900})
        run_rathi(page, base_url)
        page.get_by_role("button", name="Reject and hold").click()
        assert page.locator("#person .error").inner_text() == "Write a reason to reject."
        page.locator("#person-reason").fill("Not in this month's budget")
        page.get_by_role("button", name="Reject and hold").click()
        page.wait_for_selector("#person .person-outcome")
        assert page.locator("#verdict").inner_text().startswith("Hold")
        assert page.locator("#steps .role-head.r-person").count() == 1
        assert "Not in this month's budget" in page.locator("#steps .step.k-decision").inner_text()
        page.locator("#lang").click()
        page.get_by_text("Anda menolaknya", exact=False).wait_for()
        assert no_sideways_scroll(page)
        browser.close()


def test_a_person_approves_on_iphone_13(base_url: str) -> None:
    with pw.sync_playwright() as p:
        browser = launch(p, "webkit")
        context = browser.new_context(**p.devices["iPhone 13"])
        page = context.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        run_rathi(page, base_url)
        assert no_sideways_scroll(page)
        out = os.environ.get("AUTOPILOT_BUKTI_DIR")
        if out:
            page.locator("#result").screenshot(path=os.path.join(out, "aih26-q4-kad-iphone13.png"))
        page.get_by_role("button", name="Approve payment").click()
        page.wait_for_selector("#person .person-outcome")
        assert page.locator("#verdict").inner_text().startswith("Pay")
        assert "scheduled the payment" in page.locator("#person .person-outcome").inner_text()
        assert page.get_by_role("button", name="Approve payment").count() == 0
        assert no_sideways_scroll(page)
        if out:
            page.locator("#result").screenshot(path=os.path.join(out, "aih26-q4-lulus-iphone13.png"))
        assert errors == []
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
            # The whole page is taller than the 32767 px WebKit can capture; the first screen is the evidence.
            page.screenshot(path=os.path.join(out, "aih26-t3a-iphone13.png"))
            page.locator("#unit-cost").screenshot(path=os.path.join(out, "aih26-p16-kos-iphone13.png"))
        assert errors == []
        browser.close()


def run_with_notes(tmp_path: Path, notes: list[Any]) -> list[str]:
    """Remember the notes, run Shree Forgings at 320 px, return the trace's step names and recalled notes."""
    store = MemoryStore(load_config().memory.model_copy(update={"path": str(tmp_path / "m.json")}))
    store.remember(notes)
    port = free_port()
    limiter = RateLimiter(1000, 1000)
    app = create_app(load_server_config(), load_config(), scripted_clients, limiter, memory=store)  # type: ignore[arg-type]
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    while not server.started:
        time.sleep(0.05)
    try:
        with pw.sync_playwright() as p:
            browser = launch(p, "chromium")
            page = browser.new_page(viewport={"width": 320, "height": 900})
            page.goto(f"http://127.0.0.1:{port}")
            page.wait_for_selector("body[data-ready='1']")
            page.get_by_role("button", name="Shree Forgings").click()
            page.get_by_role("button", name="Check invoice").click()
            page.wait_for_selector("#result:not([hidden])", timeout=15000)
            shown = page.locator("#steps .step .name").all_inner_texts()
            shown += page.locator("#steps .notes li").all_inner_texts()
            browser.close()
            return shown
    finally:
        server.should_exit = True
        thread.join(5)


def test_one_recalled_note_is_singular(tmp_path: Path) -> None:
    """The trace said "recalls earlier runs 1 notes": a count of one takes the singular form."""
    from engine.memory import Note

    names = run_with_notes(
        tmp_path,
        [Note(key="vendor:V-117", text="Shree Forge SF/1187 Pune was held earlier", tags=["SF/1187"])],
    )
    assert "1 note" in names and "1 notes" not in names, names


def test_recalled_notes_name_the_reason_in_words(tmp_path: Path) -> None:
    """The live page showed "... was held (bank_change_unverified)": the code is replaced by its label, both
    for a note that carries the code in its own field and for an older note that has it only in the text."""
    from engine.memory import Note

    code = "bank_change_unverified"
    label = json.loads((Path(__file__).parent.parent / "web/i18n/en.json").read_text())[f"reason.{code}"]
    notes = [
        Note(
            key="vendor:V-117",
            text=f"invoice SF/1187 from Shree Forge was held ({code})",
            tags=["SF/1187"],
            reason=code,
        ),
        Note(
            key="vendor:V-117",
            text=f"invoice SF/1190 from Shree Forge was held ({code}: new IFSC)",
            tags=["SF/1190"],
        ),
    ]
    shown = run_with_notes(tmp_path, notes)
    texts = [s for s in shown if "Shree Forge was held" in s]
    assert len(texts) == 2, shown
    assert all(code not in s and f"({label}" in s for s in texts), texts
    assert any(s.endswith(f"({label}: new IFSC)") for s in texts), texts
