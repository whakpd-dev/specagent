"""Short-term ring-buffer memory and file-backed long-term memory."""

from __future__ import annotations

import json
import os
import time
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


def _memory_path() -> Path:
    # $HOME is respected (pytest can point it at a tmp_path).
    return Path(os.path.expanduser("~")) / ".specagent" / "memory.json"


@dataclass
class ShortTermMemory:
    max_messages: int = 32
    max_chars: int = 16000
    messages: deque[dict] = field(default_factory=deque)

    def add(self, role: str, content: str, **extra: Any) -> None:
        self.messages.append({"role": role, "content": content, **extra})
        while len(self.messages) > self.max_messages:
            self.messages.popleft()
        self._trim_to_budget()

    def extend(self, msgs: list[dict]) -> None:
        for m in msgs:
            self.messages.append(m)
        while len(self.messages) > self.max_messages:
            self.messages.popleft()
        self._trim_to_budget()

    def _trim_to_budget(self) -> None:
        # Keep trimming oldest non-system messages until within char budget.
        while self._size() > self.max_chars and len(self.messages) > 2:
            for i, m in enumerate(self.messages):
                if m.get("role") != "system":
                    del self.messages[i]
                    break
            else:
                break

    def _size(self) -> int:
        return sum(len(str(m.get("content") or "")) for m in self.messages)

    def as_list(self) -> list[dict]:
        return list(self.messages)

    def clear(self) -> None:
        self.messages.clear()


class LongTermMemory:
    """JSON file at ~/.specagent/memory.json with facts/lessons/runs."""

    def __init__(self, path: Path | None = None, read_only: bool = False) -> None:
        self.path = Path(path) if path else _memory_path()
        self.read_only = read_only
        self.data: dict[str, Any] = {"facts": [], "lessons": [], "runs": []}
        self._load()

    def _load(self) -> None:
        if self.path.exists():
            try:
                self.data = json.loads(self.path.read_text("utf-8"))
            except json.JSONDecodeError:
                # Corrupt memory shouldn't block the run; start fresh but
                # preserve the broken file alongside for debugging.
                self.path.rename(self.path.with_suffix(".json.bak"))
                self.data = {"facts": [], "lessons": [], "runs": []}
        self.data.setdefault("facts", [])
        self.data.setdefault("lessons", [])
        self.data.setdefault("runs", [])

    def save(self) -> None:
        if self.read_only:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self.data, indent=2, ensure_ascii=False), "utf-8")

    def add_fact(self, fact: str) -> None:
        if fact and fact not in self.data["facts"]:
            self.data["facts"].append(fact)
            self.save()

    def add_lesson(self, lesson: str) -> None:
        if lesson and lesson not in self.data["lessons"]:
            self.data["lessons"].append(lesson)
            self.save()

    def record_run(self, spec_title: str, ok: bool) -> None:
        self.data["runs"].append(
            {"ts": int(time.time()), "spec_title": spec_title, "ok": bool(ok)}
        )
        self.save()

    def show(self) -> dict[str, Any]:
        return dict(self.data)

    def clear(self) -> None:
        self.data = {"facts": [], "lessons": [], "runs": []}
        self.save()
