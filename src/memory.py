"""Private, persistent per-agent memory.

Laws enforced here:
- Every agent owns a private memory store. There is NO API in this module
  that can read another agent's file: the path is fixed at construction
  time from the agent's own id, and no method accepts a path argument.
- Memory is persistent across runs (append-only JSONL on disk).
- Memory is never shared with other agents; the swarm passes each agent
  only its own PrivateMemory instance.
"""

from __future__ import annotations

import json
import os
import time
from typing import List


class PrivateMemory:
    """Append-only JSONL memory bound to exactly one agent id.

    The file lives at ``<base_dir>/<agent_id>.jsonl``. Each line is a JSON
    object: ``{"ts": <epoch float>, "text": <str>}``.

    There is deliberately no method that takes a path or an agent id, so
    no caller can use this class to read another agent's memory.
    """

    def __init__(self, agent_id: str, base_dir: str = "memory") -> None:
        if not agent_id or "/" in agent_id or os.sep in agent_id or "\\" in agent_id or ".." in agent_id:
            raise ValueError(f"invalid agent id for memory: {agent_id!r}")
        self.agent_id = agent_id
        self.base_dir = base_dir
        self.path = os.path.join(base_dir, f"{agent_id}.jsonl")
        # create the JSONL file on construction so it always exists
        os.makedirs(self.base_dir, exist_ok=True)
        if not os.path.exists(self.path):
            open(self.path, "a", encoding="utf-8").close()

    # -- writing ---------------------------------------------------------

    def remember(self, text: str) -> None:
        """Append one fact/note to THIS agent's private memory."""
        text = str(text)
        os.makedirs(self.base_dir, exist_ok=True)
        record = {"ts": time.time(), "text": text}
        with open(self.path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, ensure_ascii=False) + "\n")

    # -- reading ---------------------------------------------------------

    def _read_all(self) -> List[str]:
        if not os.path.exists(self.path):
            return []
        out: List[str] = []
        with open(self.path, "r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    out.append(json.loads(line)["text"])
                except (json.JSONDecodeError, KeyError):
                    # tolerate corrupt lines rather than losing the rest
                    continue
        return out

    def recall(self, query: str) -> List[str]:
        """Return entries whose text contains the (case-insensitive) query.

        An empty query returns everything.
        """
        query = str(query).lower().strip()
        entries = self._read_all()
        if not query:
            return entries
        return [e for e in entries if query in e.lower()]

    def all(self) -> List[str]:
        """Return every entry in this agent's memory, oldest first."""
        return self._read_all()

    def __repr__(self) -> str:  # pragma: no cover
        return f"PrivateMemory(agent_id={self.agent_id!r}, path={self.path!r})"