"""HTTP API: health, starting a run, the live trace stream, input checks, rate limits and back-pressure."""

from __future__ import annotations

import json
from collections.abc import Sequence
from typing import Any

import pytest
from fastapi.testclient import TestClient

from api.app import create_app
from api.limits import RateLimiter, SpendMeter
from api.settings import ServerConfig, load_server_config
from engine.config import load_config
from engine.fake_client import FakeClient, call, say
from engine.memory import MemoryStore
from engine.messages import Message, ModelReply
from tests.scripted import PLANNER_SAYS, Gate, scripted_clients

SHREE = "Tax invoice SF/1187 from Shree Forge, Pune. Pay to YESB0000417 ••••2286. Our new bank account."


def no_memory() -> MemoryStore:
    return MemoryStore(load_config().memory.model_copy(update={"enabled": False}))


def make_app(server: ServerConfig | None = None, clients: Any = scripted_clients, **kw: Any) -> TestClient:
    """The real app with scripted models; memory off unless a store is given, so tests never share notes."""
    kw.setdefault("memory", no_memory())
    return TestClient(create_app(server or load_server_config(), load_config(), clients, **kw))


def make_client(**overrides: Any) -> TestClient:
    server = load_server_config()
    for key, value in overrides.items():
        section, name = key.split("__")
        setattr(getattr(server, section), name, value)
    return make_app(server)


def read_stream(
    client: TestClient, url: str, headers: dict[str, str] | None = None
) -> list[tuple[str, dict[str, Any]]]:
    events: list[tuple[str, dict[str, Any]]] = []
    with client.stream("GET", url, headers=headers or {}) as res:
        assert res.headers["content-type"].startswith("text/event-stream")
        kind = ""
        for line in res.iter_lines():
            if line.startswith("event: "):
                kind = line[7:]
            elif line.startswith("data: "):
                events.append((kind, json.loads(line[6:])))
                if kind == "end":
                    break
    return events


def test_health_names_providers_without_calling_them() -> None:
    res = make_client().get("/health")
    assert res.status_code == 200
    body = res.json()
    assert body["ok"] is True and body["domain"] == "payables"
    assert body["providers"] == [p.name for p in load_config().providers]


def test_run_streams_every_step_then_the_summary() -> None:
    client = make_client()
    res = client.post("/api/run", json={"input": SHREE})
    assert res.status_code == 202
    run_id = res.json()["run_id"]
    events = read_stream(client, res.json()["events"])
    steps = [d for k, d in events if k == "step"]
    tools = [s["name"] for s in steps if s["kind"] == "tool" and s["role"] == "executor"]
    assert tools == ["search_vendors", "get_vendor", "validate_gstin", "hold_invoice"]
    assert [s["index"] for s in steps] == list(range(len(steps)))
    gstin = next(s for s in steps if s["name"] == "validate_gstin")
    assert gstin["output"]["valid"] is True
    kind, summary = events[-1]
    assert kind == "end" and summary["status"] == "done"
    assert summary["tool_calls"] == sum(1 for s in steps if s["kind"] == "tool")
    assert "Decision: HOLD" in summary["answer"]  # raw model text, Markdown included
    stored = client.get(f"/api/runs/{run_id}").json()
    assert stored["finished"] is True and len(stored["trace"]) == len(steps)


def test_live_runs_use_three_roles_and_the_verifier_decides() -> None:
    client = make_client()
    res = client.post("/api/run", json={"input": SHREE})
    events = read_stream(client, res.json()["events"])
    steps = [d for k, d in events if k == "step"]
    models = [s["role"] for s in steps if s["kind"] == "model"]
    assert models[0] == "planner" and "executor" in models and models[-1] == "verifier"
    plan = next(s for s in steps if s["kind"] == "plan")
    assert plan["role"] == "planner" and len(plan["output"]["steps"]) == 4
    verifier_tools = {s["name"] for s in steps if s["kind"] == "tool" and s["role"] == "verifier"}
    assert verifier_tools == {"get_vendor"}  # read-only tools only
    verdict = next(s for s in steps if s["kind"] == "verdict")
    assert verdict["name"] == "CONFIRM"
    summary = events[-1][1]
    assert summary["mode"] == "crew" and summary["verdict"] == "confirmed" and summary["revisions"] == 0


def test_a_rejected_decision_is_undone_and_ends_with_a_person() -> None:
    client = make_client()
    res = client.post("/api/run", json={"input": "Tax invoice 1004 from Sharma Auto, Ludhiana."})
    events = read_stream(client, res.json()["events"])
    kinds = [d["kind"] for k, d in events if k == "step"]
    assert kinds.count("verdict") == 2 and "undo" in kinds and "escalate" in kinds
    summary = events[-1][1]
    assert summary["verdict"] == "escalated" and summary["revisions"] == 1


def test_single_mode_still_runs_one_agent() -> None:
    client = make_client(agents__mode="single")
    res = client.post("/api/run", json={"input": SHREE})
    steps = [d for k, d in read_stream(client, res.json()["events"]) if k == "step"]
    assert {s["role"] for s in steps if s["kind"] == "model"} == {"executor"}
    assert not any(s["kind"] in {"plan", "verdict"} for s in steps)
    assert client.get("/health").json()["mode"] == "single"


def test_public_memory_keeps_facts_but_not_free_text(tmp_path: Any) -> None:
    store = MemoryStore(load_config().memory.model_copy(update={"path": str(tmp_path / "m.json")}))
    client = make_app(memory=store)
    first = client.post("/api/run", json={"input": SHREE}).json()
    read_stream(client, first["events"])
    notes = store.notes()
    assert notes and "SF/1187" in notes[0].text and "bank_change_unverified" in notes[0].text
    assert "call-back" not in notes[0].text  # the executor's free-text detail stays out of shared memory
    second = client.post("/api/run", json={"input": SHREE}).json()
    steps = [d for k, d in read_stream(client, second["events"]) if k == "step"]
    recall = next(s for s in steps if s["kind"] == "memory" and s["name"] == "recall")
    assert any("SF/1187" in n["text"] for n in recall["output"])


def test_daily_spend_cap_refuses_public_runs_but_not_the_presenter(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AIH26_PRESENTER_TOKEN", "test-token")
    meter = SpendMeter(per_day_usd=1.0)
    meter.add(1.0)
    client = make_app(spend=meter)
    res = client.post("/api/run", json={"input": "a"})
    assert res.status_code == 429 and res.json()["detail"]["code"] == "limit_budget"
    assert int(res.headers["Retry-After"]) > 0
    ok = client.post("/api/run", json={"input": "a"}, headers={"X-Presenter-Token": "test-token"})
    assert ok.status_code == 202


def test_spend_meter_window_slides() -> None:
    now = [0.0]
    meter = SpendMeter(per_day_usd=1.0, clock=lambda: now[0])
    meter.add(0.6)
    now[0] = 3600
    meter.add(0.5)
    assert meter.check()[0] is False
    assert meter.check()[1] == 86400 - 3600 + 1  # the first 0.6 leaves the window then
    now[0] = 86400
    assert meter.check() == (True, 0) and round(meter.spent(), 2) == 0.5


def test_stream_resumes_after_last_event_id() -> None:
    client = make_client()
    res = client.post("/api/run", json={"input": "invoice"})
    url = res.json()["events"]
    full = [d for k, d in read_stream(client, url) if k == "step"]
    rest = [d for k, d in read_stream(client, f"{url}?from=3") if k == "step"]
    assert [s["index"] for s in rest] == [s["index"] for s in full[3:]]


def test_stream_resumes_after_last_event_id_header() -> None:
    client = make_client()
    url = client.post("/api/run", json={"input": "invoice"}).json()["events"]
    full = [d for k, d in read_stream(client, url) if k == "step"]
    rest = [d for k, d in read_stream(client, url, {"Last-Event-ID": "2"}) if k == "step"]
    assert [s["index"] for s in rest] == [s["index"] for s in full[3:]]


@pytest.mark.parametrize(("text", "code"), [("   ", "empty"), ("x" * 5000, "too_long")])
def test_bad_input_is_refused_with_a_code(text: str, code: str) -> None:
    res = make_client().post("/api/run", json={"input": text})
    assert res.status_code == 400
    assert res.json()["detail"]["code"] == code


def test_unknown_run_is_404() -> None:
    assert make_client().get("/api/runs/nope").status_code == 404
    assert make_client().get("/api/runs/nope/events").status_code == 404


def test_visitor_limit_returns_429_and_presenter_token_skips_it(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AIH26_PRESENTER_TOKEN", "test-token")
    server = load_server_config()
    limiter = RateLimiter(per_ip_per_hour=1, per_day=100)
    client = make_app(server, limiter=limiter)
    assert client.post("/api/run", json={"input": "a"}).status_code == 202
    res = client.post("/api/run", json={"input": "a"})
    assert res.status_code == 429
    assert res.json()["detail"]["code"] == "limit_visitor"
    assert int(res.headers["Retry-After"]) > 0
    ok = client.post("/api/run", json={"input": "a"}, headers={"X-Presenter-Token": "test-token"})
    assert ok.status_code == 202
    wrong = client.post("/api/run", json={"input": "a"}, headers={"X-Presenter-Token": "nope"})
    assert wrong.status_code == 429


def test_full_queue_answers_503() -> None:
    gate = Gate()
    server = load_server_config()
    server.runs.max_concurrent = 1
    server.runs.max_queued = 0
    client = make_app(server, gate.clients)
    try:
        assert client.post("/api/run", json={"input": "a"}).status_code == 202
        res = client.post("/api/run", json={"input": "b"})
        assert res.status_code == 503 and res.json()["detail"]["code"] == "busy"
    finally:
        gate.open.set()


def test_rate_limiter_window_slides() -> None:
    now = [1000.0]
    rl = RateLimiter(per_ip_per_hour=2, per_day=3, clock=lambda: now[0])
    assert rl.take("a")[0] and rl.take("a")[0]
    assert rl.take("a")[:2] == (False, "visitor")
    assert rl.take("b")[0]
    assert rl.take("c")[:2] == (False, "daily")
    now[0] += 3600
    assert rl.take("a")[:2] == (False, "daily")
    now[0] += 86400
    assert rl.take("a")[0]


def test_page_is_served_with_versioned_assets() -> None:
    client = make_client()
    res = client.get("/")
    assert res.status_code == 200
    assert "__V__" not in res.text and "/app.js?v=" in res.text
    assert client.get("/app.js").status_code == 200
    meta = client.get("/api/meta").json()
    assert meta["examples"] and all({"id", "vendor", "text"} <= set(e) for e in meta["examples"])


def test_page_carries_a_link_preview_card_with_absolute_urls() -> None:
    client = make_client()
    html = client.get("/").text
    base = load_server_config().server.public_url.rstrip("/")
    assert "__PUBLIC_URL__" not in html
    assert f'property="og:image" content="{base}/og.jpg?v=' in html
    assert '<meta name="twitter:card" content="summary_large_image">' in html
    card = client.get("/og.jpg")
    assert card.status_code == 200 and card.headers["content-type"] == "image/jpeg"
    assert len(card.content) <= 300_000  # larger cards show no picture in WhatsApp previews


@pytest.mark.parametrize(
    ("headers", "expected"),
    [
        ({"x-real-ip": "162.158.1.2", "cf-connecting-ip": "203.0.113.7"}, "203.0.113.7"),
        ({"x-real-ip": "198.51.100.9", "cf-connecting-ip": "203.0.113.7"}, "198.51.100.9"),
        ({"x-real-ip": "198.51.100.9"}, "198.51.100.9"),
        ({"cf-connecting-ip": "203.0.113.7"}, "testclient"),
    ],
)
def test_client_ip_believes_the_cdn_header_only_from_cdn_addresses(
    headers: dict[str, str], expected: str
) -> None:
    from starlette.requests import Request as StarletteRequest

    from api.app import client_ip

    scope = {
        "type": "http",
        "headers": [(k.encode(), v.encode()) for k, v in headers.items()],
        "client": ("testclient", 50000),
    }
    rl = load_server_config().rate_limit
    assert client_ip(StarletteRequest(scope), rl) == expected


def test_a_switched_off_tool_is_down_for_that_run_only() -> None:
    off = MemoryStore(load_config().memory.model_copy(update={"enabled": False}))
    app = create_app(load_server_config(), load_config(), scripted_clients, RateLimiter(100, 100), memory=off)  # type: ignore[arg-type]
    with TestClient(app) as client:
        meta = client.get("/api/meta").json()
        assert meta["switchable_tools"], meta
        name = meta["switchable_tools"][0]
        bad = client.post("/api/run", json={"input": "Invoice SF/1187", "tool_off": "schedule_payment"})
        assert bad.status_code == 400 and bad.json()["detail"]["code"] == "tool_off"
        ok = client.post("/api/run", json={"input": "Invoice SF/1187", "tool_off": name})
        assert ok.status_code == 202
        rec = app.state.store.get(ok.json()["run_id"])
        assert rec is not None and rec.tool_off == name
        rec.finished.wait(10)
        assert client.get(f"/api/runs/{rec.run_id}").json()["tool_off"] == name


def test_switchable_tools_must_exist_in_the_domain() -> None:
    cfg = load_server_config()
    cfg.page.switchable_tools = ["no_such_tool"]
    with pytest.raises(ValueError, match="no_such_tool"):
        create_app(cfg, load_config(), scripted_clients)  # type: ignore[arg-type]


def po_lookup_clients() -> list[FakeClient]:
    """Executor reads one purchase order by number, then pays; planner and verifier as in scripted_clients."""
    executor = [
        call("get_purchase_order", text=PLANNER_SAYS, po_number="DPP/PO/26-27/0425"),
        say("Decision: PAY"),
    ]

    def reply(messages: Sequence[Message]) -> ModelReply:
        first = messages[0].text
        if "Tools the executor can use:" in first:
            return say(PLANNER_SAYS)
        if "Decision staged by the executor" in first:
            return say("Verdict: CONFIRM — the records support the decision")
        turn = sum(1 for m in messages if m.role == "assistant")
        return executor[min(turn, len(executor) - 1)]

    return [FakeClient(reply)]


def _executor_steps(tool_off: str | None) -> list[dict[str, Any]]:
    client = make_app(clients=po_lookup_clients)
    body: dict[str, Any] = {"input": "Invoice KBPL/26-27/0418 from Kaveri Bearings"}
    if tool_off:
        body["tool_off"] = tool_off
    res = client.post("/api/run", json=body)
    assert res.status_code == 202
    steps = [d for k, d in read_stream(client, res.json()["events"]) if k == "step"]
    return [s for s in steps if s["role"] == "executor" and s["kind"] in ("tool", "fallback")]


def test_a_switched_off_tool_really_fails_and_the_run_takes_its_fallback() -> None:
    name = load_server_config().page.switchable_tools[0]
    assert name == "get_purchase_order", "this test scripts a purchase-order lookup"
    on = _executor_steps(None)
    assert [(s["kind"], s["name"], s.get("error") or None) for s in on] == [("tool", name, None)]
    off = _executor_steps(name)
    assert off[0]["kind"] == "tool" and off[0]["name"] == name
    assert off[0]["error"] == f"{name} is unavailable"
    assert [(s["kind"], s["name"]) for s in off[1:]] == [
        ("fallback", "search_purchase_orders"),
        ("tool", "search_purchase_orders"),
    ]
    assert not off[2].get("error") and off[2]["output"]["matches"], off[2]
