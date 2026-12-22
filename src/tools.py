"""Agent tools — the ONLY way agents act on the world.

Design notes (laws):
- No role is hardcoded. Tools are plain capabilities; nothing here assigns
  an agent a function or title.
- File tools are sandboxed to the repo root (no ``..`` escapes, no absolute
  paths outside the repo).
- ``remember``/``recall`` operate exclusively on the calling agent's own
  PrivateMemory; there is no tool that touches another agent's memory.
- Coordination tools (``send_message``, ``read_messages``, ``board_post``,
  ``board_read``) are the only shared surfaces. No leader tool exists.
- ``finish(answer)`` ends the whole run: it closes over a threading.Event
  and a result holder supplied by the Swarm.

The swarm uses a text/JSON action protocol: the agent emits
``{"tool": "<name>", "args": {...}}`` and the swarm dispatches via
``ToolRegistry.call``. ``TOOL_SCHEMAS`` describes the tools for the prompt.
"""

from __future__ import annotations

import json
import os
from typing import Any, Callable, Dict, List, Optional

from .memory import PrivateMemory


class ToolError(Exception):
    """Raised when a tool call is invalid or forbidden."""


class ToolRegistry:
    """Name -> callable registry with descriptions."""

    def __init__(self) -> None:
        self._tools: Dict[str, Callable[..., Any]] = {}
        self._descriptions: Dict[str, str] = {}

    def register(self, name: str, fn: Callable[..., Any], description: str = "") -> None:
        if name in self._tools:
            raise ToolError(f"tool already registered: {name}")
        self._tools[name] = fn
        self._descriptions[name] = description

    def call(self, name: str, **kwargs) -> Any:
        if name not in self._tools:
            raise ToolError(f"unknown tool: {name}")
        return self._tools[name](**kwargs)

    def names(self) -> List[str]:
        return sorted(self._tools)

    def descriptions(self) -> Dict[str, str]:
        return dict(self._descriptions)

    def __contains__(self, name: str) -> bool:
        return name in self._tools


def _safe_path(repo_root: str, rel: str) -> str:
    """Resolve ``rel`` inside ``repo_root`` or raise ToolError."""
    if not isinstance(rel, str) or not rel:
        raise ToolError("path must be a non-empty string")
    if os.path.isabs(rel):
        raise ToolError(f"absolute paths are not allowed: {rel}")
    root = os.path.realpath(repo_root)
    target = os.path.realpath(os.path.join(root, rel))
    if target != root and not target.startswith(root + os.sep):
        raise ToolError(f"path escapes repo root: {rel}")
    return target


def make_default_tools(agent, memory: PrivateMemory, bus, board,
                       repo_root: str, finish_event=None,
                       result_holder: Optional[Dict[str, Any]] = None) -> ToolRegistry:
    """Build the standard tool registry for one agent.

    Parameters
    ----------
    agent:
        The owning agent (needs ``.id``). Used only for message routing.
    memory:
        This agent's PRIVATE memory. No other agent's memory is reachable.
    bus:
        Message bus with ``send(from_id, to_id, text)`` and
        ``read(agent_id) -> list[dict]``.
    board:
        Shared board with ``post(author, text)`` and ``read(since=None)``.
    repo_root:
        Sandbox root for file tools.
    finish_event / result_holder:
        Supplied by the Swarm. ``finish(answer)`` stores the answer and
        sets the event so the run ends.
    """
    registry = ToolRegistry()
    agent_id = agent.id

    # -- private memory --------------------------------------------------

    def remember(text: str) -> str:
        memory.remember(text)
        return "remembered"

    def recall(query: str = "") -> List[str]:
        return memory.recall(query)

    registry.register("remember", remember,
                      "Store a fact in YOUR OWN private memory (never shared).")
    registry.register("recall", recall,
                      "Search YOUR OWN private memory (empty query = everything).")

    # -- coordination (messages + board only) ----------------------------

    def send_message(to: str, text: str) -> str:
        bus.send(agent_id, to, text)
        return f"sent to {to}"

    def read_messages() -> List[Dict[str, Any]]:
        return bus.read(agent_id)

    def board_post(text: str) -> str:
        board.post(agent_id, text)
        return "posted"

    def board_read(since: int = 0) -> List[Dict[str, Any]]:
        return board.read(since=since if since else None)

    registry.register("send_message", send_message,
                      "Send a message to another agent by id. No leader exists.")
    registry.register("read_messages", read_messages,
                      "Read your inbox (undelivered messages for you).")
    registry.register("board_post", board_post,
                      "Post a note to the shared board.")
    registry.register("board_read", board_read,
                      "Read the shared board (since=seq for incremental).")

    # -- sandboxed file tools --------------------------------------------

    def read_file(path: str) -> str:
        target = _safe_path(repo_root, path)
        if not os.path.exists(target):
            raise ToolError(f"no such file: {path}")
        with open(target, "r", encoding="utf-8") as fh:
            return fh.read()

    def write_file(path: str, content: str) -> str:
        target = _safe_path(repo_root, path)
        os.makedirs(os.path.dirname(target) or repo_root, exist_ok=True)
        with open(target, "w", encoding="utf-8") as fh:
            fh.write(str(content))
        return f"wrote {path}"

    def list_files(path: str = ".") -> List[str]:
        target = _safe_path(repo_root, path)
        if not os.path.isdir(target):
            raise ToolError(f"not a directory: {path}")
        return sorted(os.listdir(target))

    registry.register("read_file", read_file, "Read a file inside the repo.")
    registry.register("write_file", write_file, "Write a file inside the repo.")
    registry.register("list_files", list_files, "List a directory inside the repo.")

    # -- finish -----------------------------------------------------------

    def finish(answer: str) -> str:
        if result_holder is not None:
            result_holder["answer"] = answer
            result_holder["finished_by"] = agent_id
        if finish_event is not None:
            finish_event.set()
        return "finished"

    registry.register("finish", finish,
                      "End the whole run with the final answer. Any agent may call it.")

    return registry


# -- action protocol helpers -------------------------------------------------

def parse_action(text: str) -> Optional[Dict[str, Any]]:
    """Extract the first valid JSON action object from agent output.

    Tolerates code fences and surrounding prose. Returns ``{"tool": ...,
    "args": {...}}`` or None if no valid action is found.
    """
    if not text:
        return None
    # strip common code fences
    cleaned = text.replace("```json", "```").replace("```JSON", "```")
    # try the whole string first
    candidates = [cleaned.strip()]
    # then fenced blocks
    in_block = False
    buf: List[str] = []
    for line in cleaned.splitlines():
        if line.strip().startswith("```"):
            if in_block and buf:
                candidates.append("\n".join(buf))
                buf = []
            in_block = not in_block
            continue
        if in_block:
            buf.append(line)
    if in_block and buf:
        candidates.append("\n".join(buf))

    for cand in candidates:
        try:
            obj = json.loads(cand)
        except json.JSONDecodeError:
            # try to find a JSON object substring
            start = cand.find("{")
            if start == -1:
                continue
            depth = 0
            for i in range(start, len(cand)):
                if cand[i] == "{":
                    depth += 1
                elif cand[i] == "}":
                    depth -= 1
                    if depth == 0:
                        try:
                            obj = json.loads(cand[start:i + 1])
                        except json.JSONDecodeError:
                            break
                        else:
                            cand = cand[start:i + 1]
                        break
            else:
                continue
            try:
                obj = json.loads(cand)
            except json.JSONDecodeError:
                continue
        if isinstance(obj, dict) and "tool" in obj:
            args = obj.get("args", {})
            if not isinstance(args, dict):
                args = {}
            return {"tool": str(obj["tool"]), "args": args}
    return None


TOOL_SCHEMAS: List[Dict[str, Any]] = [
    {"name": "remember", "description": "Store a fact in your own private memory.",
     "args": {"text": "string"}},
    {"name": "recall", "description": "Search your own private memory.",
     "args": {"query": "string (optional, empty = all)"}},
    {"name": "send_message", "description": "Message another agent by id.",
     "args": {"to": "agent id", "text": "string"}},
    {"name": "read_messages", "description": "Read your inbox.", "args": {}},
    {"name": "board_post", "description": "Post to the shared board.",
     "args": {"text": "string"}},
    {"name": "board_read", "description": "Read the shared board.",
     "args": {"since": "int seq (optional)"}},
    {"name": "read_file", "description": "Read a repo file.",
     "args": {"path": "string"}},
    {"name": "write_file", "description": "Write a repo file.",
     "args": {"path": "string", "content": "string"}},
    {"name": "list_files", "description": "List a repo directory.",
     "args": {"path": "string (optional, default '.')"}},
    {"name": "finish", "description": "End the run with the final answer.",
     "args": {"answer": "string"}},
]