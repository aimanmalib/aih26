"""Self-running mode: task files dropped in an inbox are worked by the crew with no person in the loop.

Each `*.txt` file in the inbox is one task. After its run the file moves to `inbox/done/`, one result line is
appended to the outbox, and every decision that needs a person is appended to the approvals queue. A person
only acts on that queue: the approval gate is the one place a human is needed.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from engine.config import AutorunSettings
from engine.crew import Crew

NeedsPerson = Callable[[dict[str, Any]], bool]


def _append(path: Path, row: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(row, ensure_ascii=False, default=str) + "\n")


@dataclass
class Autorun:
    settings: AutorunSettings
    make_crew: Callable[[dict[str, Any]], Crew]  # a crew whose tools work on this state
    new_state: Callable[[], dict[str, Any]]
    decisions: Callable[[dict[str, Any]], list[dict[str, Any]]]
    needs_person: NeedsPerson

    @property
    def inbox(self) -> Path:
        return self.settings.resolve(self.settings.inbox)

    def pending(self) -> list[Path]:
        return sorted(p for p in self.inbox.glob("*.txt") if p.is_file())

    def process(self, path: Path) -> dict[str, Any]:
        task = path.read_text(encoding="utf-8")
        state = self.new_state()
        result = self.make_crew(state).run(task, state=state)
        decisions = self.decisions(state)
        row = {
            "file": path.name,
            "run_id": result.run_id,
            "status": result.status,
            "verdict": result.verdict,
            "revisions": result.revisions,
            "recalled": len(result.recalled),
            "decisions": decisions,
            "seconds": round(result.seconds, 3),
            "cost_usd": result.cost_usd,
            "at": time.time(),
        }
        _append(self.settings.resolve(self.settings.outbox), row)
        for d in decisions:
            if self.needs_person(d):
                _append(
                    self.settings.resolve(self.settings.approvals),
                    {"file": path.name, "run_id": result.run_id, "decision": d, "at": row["at"]},
                )
        done = self.inbox / "done"
        done.mkdir(parents=True, exist_ok=True)
        path.replace(done / path.name)
        return row

    def once(self) -> list[dict[str, Any]]:
        return [self.process(p) for p in self.pending()]

    def watch(self, *, rounds: int | None = None, sleep: Callable[[float], None] = time.sleep) -> int:
        """Poll the inbox every `interval_s`; `rounds` bounds the loop (None = until stopped)."""
        handled = 0
        n = 0
        while rounds is None or n < rounds:
            handled += len(self.once())
            n += 1
            if rounds is None or n < rounds:
                sleep(self.settings.interval_s)
        return handled
