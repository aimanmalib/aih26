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


def words(text: str) -> set[str]:
    out = set()
    for w in _WORD.findall(text):
        w = w.lower().strip("-/")
        if len(w) >= 3 and w not in _STOP:
            out.add(w)
    return out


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
            kept = (self._load() + notes)[-self.settings.max_notes :]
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
        for n in self.notes():
            hits = len(want & words(" ".join([n.key, n.text, *n.tags])))
            if hits >= self.settings.min_overlap:
                scored.append((hits, n.at, n))
        scored.sort(key=lambda x: (x[0], x[1]), reverse=True)
        return [n for _, _, n in scored[: self.settings.max_recall]]
