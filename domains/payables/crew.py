"""Payables hooks for the three-role crew: undo and hand over decisions, and what to remember after a run."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from engine.crew import CrewHooks
from engine.memory import Note

HERE = Path(__file__).resolve().parent
_LABEL = {"paid": "paid", "held": "held", "approval_requested": "sent to a person"}


def _mark(world: dict[str, Any]) -> int:
    return len(world["decisions"])


def _outcome(world: dict[str, Any], mark: int) -> list[dict[str, Any]]:
    return list(world["decisions"][mark:])


def _undo(world: dict[str, Any], mark: int) -> None:
    del world["decisions"][mark:]  # in place: the write tools hold this same list


def _redo(world: dict[str, Any], staged: list[dict[str, Any]]) -> None:
    world["decisions"].extend(staged)


def _escalate(world: dict[str, Any], undone: list[dict[str, Any]], reason: str) -> None:
    first = undone[0] if undone else {}
    world["decisions"].append(
        {
            "status": "approval_requested",
            "vendor_id": first.get("vendor_id", ""),
            "invoice_number": first.get("invoice_number", ""),
            "reason_code": "other",
            "detail": f"Needs a person: {reason}"[:400],
        }
    )


def _notes(
    world: dict[str, Any], decisions: list[dict[str, Any]], run_id: str, *, keep_detail: bool = True
) -> list[Note]:
    vendors = world["vendors"]
    out = []
    for d in decisions:
        v = vendors.get(d.get("vendor_id", ""), {})
        name = v.get("name", "an unknown supplier")
        code = d.get("reason_code", "")
        why = f" ({code}: {d.get('detail', '')})" if code and keep_detail else (f" ({code})" if code else "")
        amount = f" for INR {d['amount_inr']:,.2f}" if d.get("amount_inr") else ""
        text = (
            f"{world.get('as_of', '')}: invoice {d.get('invoice_number') or '?'} from {name} "
            f"{d.get('vendor_id') or ''} was {_LABEL.get(d['status'], d['status'])}{amount}{why}"
        )
        tags = [name, *v.get("aliases", []), v.get("gstin", ""), d.get("invoice_number", "")]
        out.append(
            Note(
                key=f"vendor:{d.get('vendor_id') or 'unknown'}",
                text=text,
                tags=[t for t in tags if t],
                run_id=run_id,
                topic=f"{d.get('vendor_id') or '?'}|{d.get('invoice_number') or '?'}|{d['status']}|{code}",
                reason=code,
            )
        )
    return out


def hooks(*, keep_detail: bool = True) -> CrewHooks:
    """keep_detail=False drops the free-text reason from memory notes (shared public memory)."""
    return CrewHooks(
        planner_prompt=(HERE / "planner.md").read_text(encoding="utf-8"),
        verifier_prompt=(HERE / "verifier.md").read_text(encoding="utf-8"),
        mark=_mark,
        outcome=_outcome,
        undo=_undo,
        redo=_redo,
        escalate=_escalate,
        notes=lambda world, decisions, run_id: _notes(world, decisions, run_id, keep_detail=keep_detail),
    )
