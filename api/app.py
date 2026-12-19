"""FastAPI application: health, run endpoints, live trace stream (server-sent events) and the static page."""

from __future__ import annotations

import asyncio
import hashlib
import ipaddress
import json
import os
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Literal

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from api.limits import RateLimiter, SpendMeter
from api.runs import Busy, ClientsFactory, NotAwaiting, RunStore
from api.settings import RateLimitSection, ServerConfig, load_server_config
from domains import load_domain
from engine.config import AgentConfig, load_config
from engine.factory import build_clients
from engine.memory import MemoryStore

WEB = Path(__file__).resolve().parent.parent / "web"


def asset_version(web: Path = WEB) -> str:
    """Short hash of the page's assets, appended as ?v= so no cache pairs an old script with a new page."""
    h = hashlib.sha256()
    for f in sorted(p for p in web.rglob("*") if p.is_file() and p.suffix in {".js", ".css", ".json"}):
        h.update(f.read_bytes())
    return h.hexdigest()[:10]


class RunRequest(BaseModel):
    input: str
    tool_off: str | None = None  # one of [page] switchable_tools, unavailable for this run


class DecisionRequest(BaseModel):
    decision: Literal["approve", "reject"]
    reason: str = Field(default="", max_length=2000)


def client_ip(request: Request, rl: RateLimitSection) -> str:
    """The visitor's address: the CDN header only when the proxy saw a CDN address, else the proxy's view."""
    peer = (request.headers.get(rl.peer_ip_header) or "").split(",")[0].strip()
    if not peer:
        peer = request.client.host if request.client else "unknown"
    try:
        addr = ipaddress.ip_address(peer)
    except ValueError:
        return peer
    if any(addr in net for net in rl.cdn_ip_ranges):
        forwarded = (request.headers.get(rl.cdn_client_ip_header) or "").strip()
        if forwarded:
            return forwarded
    return peer


def create_app(
    server: ServerConfig | None = None,
    agent: AgentConfig | None = None,
    clients_factory: ClientsFactory | None = None,
    limiter: RateLimiter | None = None,
    spend: SpendMeter | None = None,
    memory: MemoryStore | None = None,
) -> FastAPI:
    server = server or load_server_config()
    agent = agent or load_config()
    agent_cfg = agent
    factory: ClientsFactory = clients_factory or (lambda: build_clients(agent_cfg))
    domain = load_domain(server.server.domain)
    unknown = set(server.page.switchable_tools) - set(domain.registry(domain.new_world()).names())
    if unknown:
        raise ValueError(f"[page] switchable_tools names tools the domain does not have: {sorted(unknown)}")
    rl = server.rate_limit
    limiter = limiter or RateLimiter(rl.runs_per_ip_per_hour, rl.runs_per_day)
    meter = spend or SpendMeter(rl.daily_cost_usd)
    ag = server.agents
    memory = memory or MemoryStore(
        agent.memory.model_copy(update={"enabled": ag.memory, "path": ag.memory_path})
    )
    store = RunStore(
        agent,
        domain,
        factory,
        max_concurrent=server.runs.max_concurrent,
        max_queued=server.runs.max_queued,
        keep_last=server.runs.keep_last,
        mode=ag.mode,
        memory=memory,
        keep_detail=ag.memory_keeps_detail,
        on_cost=meter.add,
        approvals_path=ag.approvals_path or None,
    )
    decision_limiter = RateLimiter(rl.decisions_per_ip_per_hour, rl.decisions_per_day)
    presenter_token = os.environ.get(rl.presenter_token_env, "")

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        yield
        store.shutdown()

    app = FastAPI(title="Vouch", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    app.state.store = store

    @app.get("/health")
    def health() -> dict[str, Any]:
        return {
            "ok": True,
            "domain": domain.name,
            "providers": [p.name for p in agent_cfg.providers],
            "mode": ag.mode,
            "open_runs": store.open_runs(),
        }

    @app.get("/api/meta")
    def meta() -> dict[str, Any]:
        return {
            "domain": domain.name,
            "examples": domain.examples,
            "max_input_chars": server.runs.max_input_chars,
            "mode": ag.mode,
            "providers": [p.name for p in agent_cfg.providers],
            "switchable_tools": server.page.switchable_tools,
            "video_url": server.page.video_url,
            "decision_reason_max_chars": rl.decision_reason_max_chars,
        }

    @app.post("/api/run", status_code=202)
    def start_run(body: RunRequest, request: Request) -> JSONResponse:
        text = body.input.strip()
        if not text:
            raise HTTPException(400, detail={"code": "empty"})
        if len(text) > server.runs.max_input_chars:
            raise HTTPException(400, detail={"code": "too_long", "max": server.runs.max_input_chars})
        if body.tool_off and body.tool_off not in server.page.switchable_tools:
            raise HTTPException(400, detail={"code": "tool_off"})
        token = request.headers.get(rl.presenter_header, "")
        if not (presenter_token and token == presenter_token):
            within, wait = meter.check()
            if not within:
                return JSONResponse(
                    {"detail": {"code": "limit_budget", "retry_after": wait}},
                    status_code=429,
                    headers={"Retry-After": str(wait)},
                )
            ok, reason, retry = limiter.take(client_ip(request, rl))
            if not ok:
                return JSONResponse(
                    {"detail": {"code": f"limit_{reason}", "retry_after": retry}},
                    status_code=429,
                    headers={"Retry-After": str(retry)},
                )
        try:
            rec = store.start(text, tool_off=body.tool_off)
        except Busy:
            return JSONResponse({"detail": {"code": "busy"}}, status_code=503, headers={"Retry-After": "10"})
        return JSONResponse(
            {"run_id": rec.run_id, "events": f"/api/runs/{rec.run_id}/events"},
            status_code=202,
        )

    @app.post("/api/runs/{run_id}/decision")
    def decide(run_id: str, body: DecisionRequest, request: Request) -> JSONResponse:
        """A person approves or rejects the invoice a finished run sent them; accepted once per run."""
        reason = " ".join(body.reason.split())
        if len(reason) > rl.decision_reason_max_chars:
            raise HTTPException(400, detail={"code": "reason_too_long", "max": rl.decision_reason_max_chars})
        if body.decision == "reject" and not reason:
            raise HTTPException(400, detail={"code": "reason_required"})
        if store.get(run_id) is None:
            raise HTTPException(404, detail={"code": "not_found"})
        token = request.headers.get(rl.presenter_header, "")
        if not (presenter_token and token == presenter_token):
            ok, why, retry = decision_limiter.take(client_ip(request, rl))
            if not ok:
                return JSONResponse(
                    {"detail": {"code": f"limit_{why}", "retry_after": retry}},
                    status_code=429,
                    headers={"Retry-After": str(retry)},
                )
        try:
            new_steps = store.decide(run_id, body.decision, reason)
        except KeyError:
            raise HTTPException(404, detail={"code": "not_found"}) from None
        except NotAwaiting:
            raise HTTPException(409, detail={"code": "not_awaiting"}) from None
        rec = store.get(run_id)
        summary = rec.summary() if rec else {}
        return JSONResponse({**summary, "new_steps": new_steps})

    @app.get("/api/runs/{run_id}")
    def get_run(run_id: str) -> dict[str, Any]:
        rec = store.get(run_id)
        if rec is None:
            raise HTTPException(404, detail={"code": "not_found"})
        return {**rec.summary(), "trace": list(rec.steps)}

    @app.get("/api/runs/{run_id}/events")
    async def run_events(run_id: str, request: Request) -> StreamingResponse:
        rec = store.get(run_id)
        if rec is None:
            raise HTTPException(404, detail={"code": "not_found"})
        start = request.headers.get("last-event-id") or request.query_params.get("from") or "0"
        cursor = int(start) + 1 if request.headers.get("last-event-id") else max(0, int(start))
        poll, keepalive = server.runs.sse_poll_s, server.runs.sse_keepalive_s

        async def stream() -> AsyncIterator[str]:
            nonlocal cursor
            yield "retry: 2000\n\n"
            quiet_since = time.monotonic()
            while True:
                while cursor < len(rec.steps):
                    yield f"id: {cursor}\nevent: step\ndata: {json.dumps(rec.steps[cursor])}\n\n"
                    cursor += 1
                    quiet_since = time.monotonic()
                if rec.finished.is_set() and cursor >= len(rec.steps):
                    yield f"event: end\ndata: {json.dumps(rec.summary())}\n\n"
                    return
                if await request.is_disconnected():
                    return
                if time.monotonic() - quiet_since > keepalive:
                    yield ": keepalive\n\n"
                    quiet_since = time.monotonic()
                await asyncio.sleep(poll)

        return StreamingResponse(
            stream(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"},
        )

    @app.middleware("http")
    async def headers(request: Request, call_next: Any) -> Any:
        response = await call_next(request)
        path = request.url.path
        if path == "/" or path.endswith((".html", ".json", ".js", ".css")):
            response.headers.setdefault("Cache-Control", "no-cache")
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        return response

    page = (
        (WEB / "index.html")
        .read_text(encoding="utf-8")
        .replace("__V__", asset_version())
        .replace("__PUBLIC_URL__", server.server.public_url.rstrip("/"))  # link previews need absolute URLs
    )

    @app.get("/", response_class=HTMLResponse)
    @app.get("/index.html", response_class=HTMLResponse)
    def index() -> HTMLResponse:
        return HTMLResponse(page)

    app.mount("/", StaticFiles(directory=WEB, html=True), name="web")
    return app


def main() -> None:
    import uvicorn

    cfg = load_server_config()
    uvicorn.run(create_app(cfg), host=cfg.server.host, port=cfg.server.port, proxy_headers=True)


if __name__ == "__main__":
    main()
