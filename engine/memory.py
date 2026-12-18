"""Memory across runs: short notes about earlier outcomes in one JSON file, recalled by shared words."""

from __future__ import annotations

import json
import os
import re
import tempfile
import threading
import time
from pathlib import Path

from pydantic import BaseModel, Field

from engine.config import MemorySettings

_WORD = re.compile(r"[0-9A-Za-z][0-9A-Za-z/-]*")
_STOP = {"the", "and", "for", "from", "with", "invoice", "inr", "pvt", "ltd", "llp", "to", "of", "on", "in"}


class Note(BaseModel):
    key: str  # what the note is about, e.g. "vendor:V-117"
    text: str
    tags: list[str] = Field(default_factory=list)  # extra words to be found by (names, numbers)
    run_id: str = ""
    at: float = Field(default_factory=time.time)
    # Notes with the same non-empty topic are one fact (e.g. supplier + invoice + decision): a newer one
    # replaces the older one instead of piling up. Empty = the key and text together are the topic.
    topic: str = ""
    seen: int = 1  # how many runs reached this same fact
    reason: str = ""  # the decision's reason code, kept apart so the page can name it in words

    def same_fact(self) -> str:
        return self.topic or f"{self.key}\n{self.text}"


def words(text: str) -> set[str]:
    out = set()
    for w in _WORD.findall(text):
        w = w.lower().strip("-/")
        if len(w) >= 3 and w not in _STOP:
            out.add(w)
    return out


def _merge(old: list[Note], new: list[Note]) -> list[Note]:
    """Old notes then new ones, keeping one note per fact: the newest text and time, the summed count."""
    by_fact: dict[str, Note] = {}
    for n in [*old, *new]:
        prev = by_fact.pop(n.same_fact(), None)  # pop + re-insert moves the fact to the newest end
        by_fact[n.same_fact()] = n.model_copy(update={"seen": n.seen + prev.seen}) if prev else n
    return list(by_fact.values())


class MemoryStore:
    """Thread-safe and written atomically. When disabled it remembers nothing and recalls nothing."""

    def __init__(self, settings: MemorySettings, path: Path | None = None) -> None:
        self.settings = settings
        self.path = path or settings.resolved_path()
        self._lock = threading.Lock()

    @property
    def enabled(self) -> bool:
        return self.settings.enabled

    def _load(self) -> list[Note]:
        if not self.path.is_file():
            return []
        raw = json.loads(self.path.read_text(encoding="utf-8") or "[]")
        return [Note.model_validate(n) for n in raw]

    def notes(self) -> list[Note]:
        with self._lock:
            return self._load()

    def remember(self, notes: list[Note]) -> None:
        if not self.enabled or not notes:
            return
        with self._lock:
            kept = _merge(self._load(), notes)[-self.settings.max_notes :]
            self.path.parent.mkdir(parents=True, exist_ok=True)
            fd, tmp = tempfile.mkstemp(dir=self.path.parent, prefix=".memory-", suffix=".json")
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump([n.model_dump() for n in kept], fh, ensure_ascii=False, indent=1)
            os.replace(tmp, self.path)

    def recall(self, text: str) -> list[Note]:
        """Notes sharing at least `min_overlap` words with the text; best match, then newest, first."""
        if not self.enabled:
            return []
        want = words(text)
        scored = []
        for n in _merge([], self.notes()):
            hits = len(want & words(" ".join([n.key, n.text, *n.tags])))
            if hits >= self.settings.min_overlap:
                scored.append((hits, n.at, n))
        scored.sort(key=lambda x: (x[0], x[1]), reverse=True)
        return [n for _, _, n in scored[: self.settings.max_recall]]
