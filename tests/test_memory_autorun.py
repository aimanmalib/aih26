"""Memory store rules and the self-running inbox mode (scripted models, temporary folders)."""

from __future__ import annotations

import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from domains import load_domain
from engine.autorun import Autorun
from engine.config import AgentConfig, AutorunSettings, MemorySettings
from engine.fake_client import FakeClient, call, say
from engine.memory import MemoryStore, Note, words
from engine.messages import Message, ModelReply


def store(tmp_path: Path, **kw: Any) -> MemoryStore:
    return MemoryStore(MemorySettings(path=str(tmp_path / "m.json"), **kw))


def test_recall_needs_shared_words_and_ranks_best_first(tmp_path: Path) -> None:
    mem = store(tmp_path, min_overlap=2, max_recall=2)
    mem.remember(
        [
            Note(
                key="vendor:V-1", text="invoice A-1 from Kaveri Bearings was paid", tags=["Kaveri Bearings"]
            ),
            Note(key="vendor:V-2", text="invoice B-9 from Shree Forgings was held", tags=["Shree Forgings"]),
            Note(
                key="vendor:V-1", text="invoice A-2 from Kaveri Bearings was held", tags=["KBPL/26-27/0418"]
            ),
        ]
    )
    got = mem.recall("Kaveri Bearings invoice KBPL/26-27/0418")
    assert [n.text for n in got] == [
        "invoice A-2 from Kaveri Bearings was held",
        "invoice A-1 from Kaveri Bearings was paid",
    ]
    assert mem.recall("Shree") == []  # one shared word is below min_overlap


def test_oldest_notes_drop_beyond_the_cap(tmp_path: Path) -> None:
    mem = store(tmp_path, max_notes=3)
    mem.remember([Note(key=f"k{i}", text=f"note {i}") for i in range(5)])
    assert [n.key for n in mem.notes()] == ["k2", "k3", "k4"]
    assert json.loads((tmp_path / "m.json").read_text())[0]["key"] == "k2"
    assert not list(tmp_path.glob(".memory-*"))  # the temporary file was renamed into place


def test_the_same_fact_is_kept_once_with_a_newer_time_and_a_count(tmp_path: Path) -> None:
    mem = store(tmp_path)
    held = "invoice SF/1187 from Shree Forgings V-131 was held (bank_change_unverified)"
    for i in range(4):  # four runs reach the same decision on the same invoice
        mem.remember([Note(key="vendor:V-131", text=held, topic="V-131|SF/1187|held|bank", at=100.0 + i)])
    mem.remember([Note(key="vendor:V-131", text="invoice SF/1188 was paid", topic="V-131|SF/1188|paid|")])
    notes = mem.notes()
    assert [(n.text, n.seen, n.at) for n in notes[:1]] == [(held, 4, 103.0)]
    assert len(notes) == 2 and notes[-1].text == "invoice SF/1188 was paid"
    # a different decision on the same invoice is a different fact and is kept beside it
    mem.remember([Note(key="vendor:V-131", text="invoice SF/1187 was paid", topic="V-131|SF/1187|paid|")])
    assert len(mem.notes()) == 3


def test_recall_skips_repeats_already_in_an_old_file(tmp_path: Path) -> None:
    old = {"key": "vendor:V-131", "text": "invoice SF/1187 from Shree Forgings was held", "tags": []}
    (tmp_path / "m.json").write_text(json.dumps([old] * 4))  # notes written before topics existed
    got = store(tmp_path).recall("Shree Forgings invoice SF/1187")
    assert [n.text for n in got] == [old["text"]]


def test_payables_notes_name_one_fact_per_supplier_invoice_and_decision() -> None:
    from domains.payables.crew import _notes

    world = {"as_of": "2026-12-18", "vendors": {"V-1": {"name": "Kaveri Bearings"}}}
    d = {"vendor_id": "V-1", "invoice_number": "A-1", "status": "held", "reason_code": "over_limit"}
    a, b = _notes(world, [d], "r1")[0], _notes(world, [dict(d, detail="other words")], "r2")[0]
    assert a.topic == b.topic != ""
    assert _notes(world, [dict(d, status="paid", reason_code="")], "r3")[0].topic != a.topic


def test_words_ignore_filler_and_keep_codes() -> None:
    assert words("Tax invoice KBPL/26-27/0418 from Kaveri Pvt Ltd") == {"tax", "kbpl/26-27/0418", "kaveri"}


TASKS = {
    "a-kaveri.txt": "Tax invoice KBPL/26-27/0418 from Kaveri Bearings, Coimbatore. Total 1,00,064.00.",
    "b-kaveri-again.txt": "Tax invoice KBPL/26-27/0418 from Kaveri Bearings, Coimbatore. Total 1,00,064.00.",
}


def scripted(code: str, verdict: str) -> dict[str, list[FakeClient]]:
    def executor(messages: Sequence[Message]) -> ModelReply:
        if sum(1 for m in messages if m.role == "assistant") == 0:
            args = {"vendor_id": "V-122", "invoice_number": "KBPL/26-27/0418", "detail": "checked"}
            if code == "over_limit":
                return call("request_approval", reason_code=code, **args)
            return call("hold_invoice", reason_code=code, **args)
        return say("Decision: done")

    return {
        "planner": [FakeClient([say("Plan:\n1. search_vendors\n2. get_vendor")])],
        "executor": [FakeClient(executor)],
        "verifier": [FakeClient([say(verdict)])],
    }


def test_inbox_runs_without_a_person_and_queues_only_approvals(config: AgentConfig, tmp_path: Path) -> None:
    settings = AutorunSettings(
        inbox=str(tmp_path / "inbox"),
        outbox=str(tmp_path / "outbox.jsonl"),
        approvals=str(tmp_path / "approvals.jsonl"),
    )
    (tmp_path / "inbox").mkdir()
    for name, text in TASKS.items():
        (tmp_path / "inbox" / name).write_text(text, encoding="utf-8")
    (tmp_path / "inbox" / "notes.md").write_text("not a task", encoding="utf-8")
    domain = load_domain("payables")
    mem = store(tmp_path)
    scripts = iter(
        [scripted("bank_mismatch", "Verdict: CONFIRM"), scripted("over_limit", "Verdict: CONFIRM")]
    )
    runner = Autorun(
        settings=settings,
        make_crew=lambda world: domain.crew(world, config, next(scripts), mem),
        new_state=domain.new_world,
        decisions=lambda world: list(world["decisions"]),
        needs_person=lambda d: d["status"] == "approval_requested",
    )

    rows = runner.once()

    assert [r["file"] for r in rows] == ["a-kaveri.txt", "b-kaveri-again.txt"]
    assert [r["recalled"] for r in rows] == [0, 1]  # the second run remembers the first
    outbox = [json.loads(x) for x in (tmp_path / "outbox.jsonl").read_text().splitlines()]
    assert [r["decisions"][0]["status"] for r in outbox] == ["held", "approval_requested"]
    approvals = [json.loads(x) for x in (tmp_path / "approvals.jsonl").read_text().splitlines()]
    assert [(a["file"], a["decision"]["reason_code"]) for a in approvals] == [
        ("b-kaveri-again.txt", "over_limit")
    ]
    assert sorted(p.name for p in (tmp_path / "inbox" / "done").iterdir()) == sorted(TASKS)
    assert runner.pending() == [] and (tmp_path / "inbox" / "notes.md").exists()
    assert runner.watch(rounds=2, sleep=lambda _: None) == 0


def test_inbox_payment_cut_short_by_a_limit_is_queued_for_a_person(
    config: AgentConfig, tmp_path: Path
) -> None:
    cfg = config.model_copy(deep=True)
    cfg.limits.max_steps = 3
    settings = AutorunSettings(
        inbox=str(tmp_path / "inbox"),
        outbox=str(tmp_path / "outbox.jsonl"),
        approvals=str(tmp_path / "approvals.jsonl"),
    )
    (tmp_path / "inbox").mkdir()
    (tmp_path / "inbox" / "a-kaveri.txt").write_text(TASKS["a-kaveri.txt"], encoding="utf-8")

    def executor(messages: Sequence[Message]) -> ModelReply:
        if sum(1 for m in messages if m.role == "assistant") == 0:
            return call(
                "schedule_payment",
                vendor_id="V-122",
                invoice_number="KBPL/26-27/0418",
                po_number="DPP/PO/26-27/0425",
                invoice_gstin="33AABCK6104R1ZE",
                amount_inr=100064.0,
                bank_account="IOBA0000321 ••••7712",
            )
        return call("search_vendors", query="Kaveri Bearings")

    clients = {
        "planner": [FakeClient([say("Plan:\n1. search_vendors")])],
        "executor": [FakeClient(executor)],
        "verifier": [FakeClient([say("Verdict: CONFIRM")])],
    }
    domain = load_domain("payables")
    runner = Autorun(
        settings=settings,
        make_crew=lambda world: domain.crew(world, cfg, clients, store(tmp_path)),
        new_state=domain.new_world,
        decisions=lambda world: list(world["decisions"]),
        needs_person=lambda d: d["status"] == "approval_requested",
    )

    rows = runner.once()

    assert [(r["status"], r["verdict"]) for r in rows] == [("max_steps", "escalated")]
    outbox = [json.loads(x) for x in (tmp_path / "outbox.jsonl").read_text().splitlines()]
    assert [d["status"] for d in outbox[0]["decisions"]] == ["approval_requested"]
    approvals = [json.loads(x) for x in (tmp_path / "approvals.jsonl").read_text().splitlines()]
    assert [a["file"] for a in approvals] == ["a-kaveri.txt"]
