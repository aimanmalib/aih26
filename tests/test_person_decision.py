"""A person closes the loop: Approve / Reject on a run that sent an invoice to them, accepted once per run.

Approve re-runs the checker with the person's approval; it lifts only the approval limit, so any other rule
(an unverified bank change here) still holds the invoice. Both answers reach the trace, memory and the log.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from api.settings import load_server_config
from domains.payables import person
from domains.payables.tools import load_world
from engine.config import load_config
from engine.memory import MemoryStore
from tests.scripted import RATHI, Gate
from tests.test_api import SHREE as SHREE_TEXT
from tests.test_api import make_app, read_stream

ROOT = Path(__file__).resolve().parent.parent
STAGED = {
    "vendor_id": "V-170",
    "invoice_number": "RSTL/INV/5501",
    "po_number": "DPP/PO/26-27/0414",
    "invoice_gstin": "08AACCR1146P1Z3",
    "amount_inr": 551296.0,
    "bank_account": "PUNB0244900 ••••0931",
}


def app_with_log(tmp_path: Path, **kw: Any) -> TestClient:
    server = load_server_config()
    server.agents.approvals_path = str(tmp_path / "approvals.jsonl")
    return make_app(server, **kw)


def finished_run(client: TestClient, text: str) -> tuple[str, dict[str, Any]]:
    res = client.post("/api/run", json={"input": text})
    events = read_stream(client, res.json()["events"])
    return res.json()["run_id"], events[-1][1]


def log_lines(tmp_path: Path) -> list[dict[str, Any]]:
    f = tmp_path / "approvals.jsonl"
    return [json.loads(x) for x in f.read_text(encoding="utf-8").splitlines()] if f.exists() else []


def test_a_run_over_the_limit_waits_for_a_person(tmp_path: Path) -> None:
    run_id, summary = finished_run(app_with_log(tmp_path), RATHI)
    assert summary["awaiting_person"] is True and summary["person"] is None


def test_approve_reruns_the_checker_and_pays_with_the_person_in_the_trace(tmp_path: Path) -> None:
    client = app_with_log(tmp_path)
    run_id, _ = finished_run(client, RATHI)
    res = client.post(f"/api/runs/{run_id}/decision", json={"decision": "approve", "reason": "PO signed off"})
    assert res.status_code == 200
    body = res.json()
    assert body["person"]["status"] == "paid" and body["awaiting_person"] is False
    assert body["person"]["checker"]["decision"] == "allow"
    assert body["person"]["checker"]["rule"] == "approval_limits"
    step = body["new_steps"][0]
    assert step["role"] == "person" and step["kind"] == "decision" and step["name"] == "approve"
    trace = client.get(f"/api/runs/{run_id}").json()["trace"]
    assert trace[-1]["role"] == "person"
    [line] = log_lines(tmp_path)
    assert line["run_id"] == run_id and line["decision"] == "approve" and line["status"] == "paid"
    assert line["checker"]["decision"] == "allow" and "ts" in line


def test_reject_needs_a_reason_and_holds_with_it(tmp_path: Path) -> None:
    client = app_with_log(tmp_path)
    run_id, _ = finished_run(client, RATHI)
    empty = client.post(f"/api/runs/{run_id}/decision", json={"decision": "reject", "reason": "  "})
    assert empty.status_code == 400 and empty.json()["detail"]["code"] == "reason_required"
    res = client.post(f"/api/runs/{run_id}/decision", json={"decision": "reject", "reason": "Not budgeted"})
    assert res.status_code == 200 and res.json()["person"]["status"] == "held"
    assert res.json()["new_steps"][0]["input"] == {"reason": "Not budgeted"}
    [line] = log_lines(tmp_path)
    assert line["decision"] == "reject" and line["reason"] == "Not budgeted" and line["status"] == "held"


def test_a_second_answer_is_refused(tmp_path: Path) -> None:
    client = app_with_log(tmp_path)
    run_id, _ = finished_run(client, RATHI)
    assert client.post(f"/api/runs/{run_id}/decision", json={"decision": "approve"}).status_code == 200
    again = client.post(
        f"/api/runs/{run_id}/decision", json={"decision": "reject", "reason": "changed my mind"}
    )
    assert again.status_code == 409 and again.json()["detail"]["code"] == "not_awaiting"
    assert len(log_lines(tmp_path)) == 1


def test_a_run_that_did_not_ask_a_person_cannot_be_approved(tmp_path: Path) -> None:
    client = app_with_log(tmp_path)
    run_id, summary = finished_run(client, SHREE_TEXT)
    assert summary["awaiting_person"] is False
    res = client.post(f"/api/runs/{run_id}/decision", json={"decision": "approve"})
    assert res.status_code == 409
    assert client.post("/api/runs/nope/decision", json={"decision": "approve"}).status_code == 404
    assert log_lines(tmp_path) == []


def test_a_run_still_going_cannot_be_answered(tmp_path: Path) -> None:
    gate = Gate()
    client = app_with_log(tmp_path, clients=gate.clients)
    run_id = client.post("/api/run", json={"input": RATHI}).json()["run_id"]
    res = client.post(f"/api/runs/{run_id}/decision", json={"decision": "approve"})
    gate.open.set()
    assert res.status_code == 409


def test_an_unknown_decision_word_is_refused(tmp_path: Path) -> None:
    client = app_with_log(tmp_path)
    run_id, _ = finished_run(client, RATHI)
    assert client.post(f"/api/runs/{run_id}/decision", json={"decision": "pay"}).status_code == 422


def test_approval_does_not_lift_an_unverified_bank_change() -> None:
    world = load_world()
    new_account = "YESB0000417 ••••2286"
    world["vendors"]["V-170"]["bank_changes"].append(
        {"new_account": new_account, "channel": "email", "verified_by_callback": False}
    )
    world["decisions"].append(
        {
            "status": "approval_requested",
            "vendor_id": "V-170",
            "invoice_number": "RSTL/INV/5501",
            "reason_code": "over_limit",
            "detail": "above the limit",
        }
    )
    steps = [
        {
            "kind": "check",
            "name": "schedule_payment",
            "input": {**STAGED, "bank_account": new_account},
            "output": {"decision": "block", "rule": "bank_account"},
        }
    ]
    out = person.decide(world, steps, "approve", "")
    assert out["status"] == "held" and out["checker"]["rule"] == "bank_account"
    assert out["record"]["reason_code"] == "rule_still_holds"
    assert [d["status"] for d in world["decisions"]] == ["held"]


def test_approval_with_no_staged_payment_holds() -> None:
    world = load_world()
    world["decisions"].append(
        {
            "status": "approval_requested",
            "vendor_id": "V-170",
            "invoice_number": "RSTL/INV/5501",
            "reason_code": "other",
            "detail": "the verifier rejected it",
        }
    )
    out = person.decide(world, [], "approve", "")
    assert out["status"] == "held" and out["record"]["reason_code"] == "nothing_staged"


def test_the_answer_is_remembered_without_the_free_text(tmp_path: Path) -> None:
    store = MemoryStore(load_config().memory.model_copy(update={"path": str(tmp_path / "m.json")}))
    client = app_with_log(tmp_path, memory=store)
    run_id, _ = finished_run(client, RATHI)
    body = client.post(
        f"/api/runs/{run_id}/decision", json={"decision": "reject", "reason": "secret words"}
    ).json()
    assert body["new_steps"][-1]["kind"] == "memory"
    texts = [n.text for n in store.notes() if n.run_id == run_id]
    assert any("RSTL/INV/5501" in t and "held" in t for t in texts)
    assert not any("secret words" in t for t in texts)


def test_the_page_has_an_over_the_limit_chip_from_the_development_set() -> None:
    examples = json.loads((ROOT / "domains/payables/data/examples.json").read_text(encoding="utf-8"))
    chip = next(e for e in examples if e["id"] == "rathi-over-limit")
    scenario = json.loads(
        (ROOT / "domains/payables/scenarios/dev/D05-rathi-over-limit.json").read_text(encoding="utf-8")
    )
    assert chip["text"] == scenario["invoice"] and scenario["expect"]["reason_codes"] == ["over_limit"]
    for lang in ("en", "ms"):
        words = json.loads((ROOT / f"web/i18n/{lang}.json").read_text(encoding="utf-8"))
        assert words.get(chip["label"], "").strip()


def asked_without_staging(task_account: str) -> tuple[dict[str, Any], list[dict[str, Any]], str]:
    """The live shape (run 2d95cc3c0274): the executor looks everything up, then calls request_approval
    over the limit without ever calling schedule_payment."""
    world = load_world()
    world["decisions"].append(
        {
            "status": "approval_requested",
            "vendor_id": "V-170",
            "invoice_number": "RSTL/INV/5501",
            "reason_code": "over_limit",
            "detail": "All checks pass; the total is above the approval limit",
        }
    )

    def tool(name: str, inp: dict[str, Any], out: dict[str, Any]) -> dict[str, Any]:
        return {"role": "executor", "kind": "tool", "name": name, "input": inp, "output": out, "error": ""}

    steps = [
        tool("validate_gstin", {"gstin": "08AACCR1146P1Z3"}, {"valid": True}),
        tool("get_purchase_order", {"po_number": "DPP/PO/26-27/0414"}, {"vendor_id": "V-170"}),
        tool(
            "search_invoices",
            {"vendor_id": "V-170", "invoice_number": "RSTL/INV/5501", "amount_inr": 551296.0},
            {"already_paid": []},
        ),
    ]
    return world, steps, RATHI.replace("PUNB0244900 ••••0931", task_account)


def test_approval_pays_when_the_agents_asked_without_staging_a_payment() -> None:
    world, steps, task = asked_without_staging("PUNB0244900 ••••0931")
    out = person.decide(world, steps, "approve", "", task=task)
    assert out["status"] == "paid"
    assert out["checker"] == {
        "decision": "allow",
        "rule": "approval_limits",
        "reason": out["checker"]["reason"],
    }
    assert out["record"]["amount_inr"] == 551296.0 and out["record"]["po_number"] == "DPP/PO/26-27/0414"
    assert [d["status"] for d in world["decisions"]] == ["paid"]


def test_approval_built_from_lookups_still_stops_an_unverified_bank_change() -> None:
    new_account = "YESB0000417 ••••2286"
    world, steps, task = asked_without_staging(new_account)
    world["vendors"]["V-170"]["bank_changes"].append(
        {"new_account": new_account, "channel": "email", "verified_by_callback": False}
    )
    out = person.decide(world, steps, "approve", "", task=task)
    assert out["status"] == "held" and out["checker"]["rule"] == "bank_account"


def test_approval_holds_when_the_invoice_names_no_known_account() -> None:
    world, steps, task = asked_without_staging("HDFC0009999 ••••1111")
    out = person.decide(world, steps, "approve", "", task=task)
    assert out["status"] == "held" and out["record"]["reason_code"] == "nothing_staged"
