"""Shared board — the single coordination surface besides messages.

The board is append-only JSONL. Every entry gets a monotonically increasing
``seq`` so agents can read incrementally (``read(since=...)``).

There is no leader, no ordering policy and no moderation: any agent may post
anything at any time. The board only guarantees thread-safe, durable appends.
"""

from __future__ import annotations

import json
import os
import threading
import time
from typing import Any, Dict, List, Optional


class Board:
    """Append-only shared board backed by a JSONL file.

    Parameters
    ----------
    path:
        Path to the JSONL file. Parent directories are created on demand.
    """

    def __init__(self, path: str = "board.jsonl") -> None:
        self.path = path
        self._lock = threading.Lock()
        parent = os.path.dirname(os.path.abspath(path))
        os.makedirs(parent, exist_ok=True)
        # Recover the sequence counter from an existing file (persistence
        # across runs) so seq numbers never collide.
        self._seq = self._recover_seq()

    def _recover_seq(self) -> int:
        seq = 0
        if os.path.exists(self.path):
            with open(self.path, "r", encoding="utf-8") as fh:
                for line in fh:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        entry = json.loads(line)
                        seq = max(seq, int(entry.get("seq", 0)))
                    except (json.JSONDecodeError, ValueError):
                        continue
        return seq

    def post(self, author: str, text: str) -> Dict[str, Any]:
        """Append an entry to the board. Returns the stored entry."""
        with self._lock:
            self._seq += 1
            entry = {
                "seq": self._seq,
                "author": author,
                "text": text,
                "ts": time.time(),
            }
            with open(self.path, "a", encoding="utf-8") as fh:
                fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
            return entry

    def read(self, since: Optional[int] = None) -> List[Dict[str, Any]]:
        """Return entries, optionally only those with ``seq > since``."""
        entries: List[Dict[str, Any]] = []
        if not os.path.exists(self.path):
            return entries
        with open(self.path, "r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    entry = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if since is None or int(entry.get("seq", 0)) > since:
                    entries.append(entry)
        return entries

    def clear(self) -> None:
        """Remove all entries. Intended for tests only."""
        with self._lock:
            if os.path.exists(self.path):
                os.remove(self.path)
            self._seq = 0