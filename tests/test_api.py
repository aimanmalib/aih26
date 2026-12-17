"""HTTP API: health, starting a run, the live trace stream, input checks, rate limits and back-pressure."""

from __future__ import annotations

import json
from typing import Any

import pytest
from fastapi.testclient import TestClient

from api.app import create_app
from api.limits import RateLimiter
from api.settings import load_server_config
from engine.config import load_config
from tests.scripted import Gate, scripted_clients


def make_client(**overrides: Any) -> TestClient:
    server = load_server_config()
    for key, value in overrides.items():
        section, name = key.split("__")
        setattr(getattr(server, section), name, value)
    app = create_app(server, load_config(), clients_factory=scripted_clients)  # type: ignore[arg-type]
    return TestClient(app)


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
    res = client.post("/api/run", json={"input": "Invoice SF/1187 from Shree Forge, Pune"})
    assert res.status_code == 202
    run_id = res.json()["run_id"]
    events = read_stream(client, res.json()["events"])
    steps = [d for k, d in events if k == "step"]
    tools = [s["name"] for s in steps if s["kind"] == "tool"]
    assert tools == ["search_vendors", "get_vendor", "validate_gstin"]
    assert [s["index"] for s in steps] == list(range(len(steps)))
    gstin = next(s for s in steps if s["name"] == "validate_gstin")
    assert gstin["output"]["valid"] is True
    kind, summary = events[-1]
    assert kind == "end" and summary["status"] == "done" and summary["tool_calls"] == 3
    assert "Decision: HOLD" in summary["answer"]  # raw model text, Markdown included
    stored = client.get(f"/api/runs/{run_id}").json()
    assert stored["finished"] is True and len(stored["trace"]) == len(steps)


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
    client = TestClient(create_app(server, load_config(), scripted_clients, limiter))  # type: ignore[arg-type]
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
    client = TestClient(create_app(server, load_config(), gate.clients))  # type: ignore[arg-type]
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
