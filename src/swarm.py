"""Swarm core: message bus, event stream, and the leaderless run loop.

Laws enforced here:
- No leader, no fixed order: agents are polled in a rotating, arbitrary
  fashion; any agent may act at any step.
- Coordination only via messages (MessageBus -> agent inboxes) and the
  shared Board.
- One shared task; the run ends the moment ANY agent calls finish(answer).
- The harness never assigns roles; roles exist only via user role_prompt
  (handled in Agent).
"""

from __future__ import annotations

import json
import os
import threading
import time
from typing import Any, Callable, Dict, List, Optional

from .agent import Agent
from .board import Board
from .tools import parse_action, TOOL_SCHEMAS


class MessageBus:
    """Direct agent-to-agent messaging. No leader, no moderation.

    Interface used by tools.py:
    - ``send(from_id, to_id, text)``
    - ``read(agent_id) -> list[dict]`` with ``from``/``text`` keys
      (drains the agent's inbox).
    """

    def __init__(self, agents: List[Agent]) -> None:
        self._agents = {a.id: a for a in agents}
        self._lock = threading.Lock()

    def send(self, from_id: str, to_id: str, text: str) -> bool:
        with self._lock:
            target = self._agents.get(to_id)
        if target is None:
            return False
        target.receive(from_id, text)
        return True

    def read(self, agent_id: str) -> List[Dict[str, Any]]:
        with self._lock:
            agent = self._agents.get(agent_id)
        if agent is None:
            return []
        return agent.drain()

    def broadcast(self, sender: str, text: str) -> None:
        with self._lock:
            targets = list(self._agents.values())
        for t in targets:
            if t.id != sender:
                t.receive(sender, text)


class EventBus:
    """Append-only JSONL event stream (SPEC §6 observability)."""

    def __init__(self, path: str = "events.jsonl") -> None:
        self.path = path
        self._lock = threading.Lock()
        parent = os.path.dirname(os.path.abspath(path))
        os.makedirs(parent, exist_ok=True)

    def emit(self, kind: str, **fields: Any) -> None:
        event = {"ts": time.time(), "kind": kind, **fields}
        with self._lock:
            with open(self.path, "a", encoding="utf-8") as fh:
                fh.write(json.dumps(event, ensure_ascii=False) + "\n")


class Swarm:
    """Leaderless swarm over one shared task.

    Parameters
    ----------
    task:
        The ONE shared task string.
    agents:
        List of Agent instances (each with role=None unless the user gave a
        role_prompt).
    board:
        Shared Board instance.
    llm_factory:
        Callable ``llm_factory(agent) -> client`` where client has
        ``.chat(messages) -> str``.
    max_steps / timeout_s:
        Budget limits (SPEC §5).
    repo_root:
        Sandbox root for file tools.
    """

    def __init__(self, task: str, agents: List[Agent], board: Board,
                 llm_factory, max_steps: int = 40, timeout_s: int = 600,
                 repo_root: str = ".", events_path: str = "events.jsonl"):
        self.task = task
        self.agents = list(agents)
        self.board = board
        self.max_steps = max_steps
        self.timeout_s = timeout_s
        self.repo_root = repo_root
        self.bus = MessageBus(self.agents)
        self.events = EventBus(events_path)

        # finish() wiring: threading.Event + result holder (per tools.py).
        self._finish_event = threading.Event()
        self._result_holder: Dict[str, Any] = {"answer": None,
                                               "finished_by": None}

        from .tools import make_default_tools
        for agent in self.agents:
            agent.tools = make_default_tools(
                agent, agent.memory, self.bus, self.board, self.repo_root,
                finish_event=self._finish_event,
                result_holder=self._result_holder,
            )

    # -- finish ---------------------------------------------------------

    @property
    def finished(self) -> bool:
        return self._finish_event.is_set()

    @property
    def result(self) -> Optional[str]:
        return self._result_holder.get("answer")

    @property
    def finished_by(self) -> Optional[str]:
        return self._result_holder.get("finished_by")

    # -- one agent step ---------------------------------------------------

    def _step(self, agent: Agent, client) -> None:
        messages: List[Dict[str, str]] = [
            {"role": "system", "content": agent.system_prompt()},
            {"role": "user", "content": f"Shared task: {self.task}"},
        ]

        # Private memory context (only THIS agent's memory).
        if agent.memory is not None:
            recalled = agent.memory.all()
            if recalled:
                messages.append({"role": "system", "content":
                                 "Your private memory:\n" +
                                 "\n".join(f"- {m}" for m in recalled)})

        # Inbox (the only coordination channel besides the board).
        inbox = self.bus.read(agent.id)
        if inbox:
            rendered = "\n".join(f"[{m['from']}]: {m['text']}" for m in inbox)
            messages.append({"role": "user", "content":
                             f"Messages you received:\n{rendered}"})

        # Tool schemas in the prompt (text/JSON protocol).
        messages.append({"role": "system", "content":
                         "Available tools (JSON schema):\n" +
                         json.dumps(TOOL_SCHEMAS, ensure_ascii=False) +
                         "\nTo act, reply with a single JSON object: "
                         '{"tool": "<name>", "args": {...}}. '
                         "You may also reply with plain text (no action). "
                         "You choose when to call finish."})

        self.events.emit("llm_request", agent=agent.id,
                         n_messages=len(messages))
        try:
            reply = client.chat(messages)
        except Exception as exc:  # endpoint down: agent simply skips its turn
            self.events.emit("llm_error", agent=agent.id, error=str(exc))
            return
        self.events.emit("llm_response", agent=agent.id, reply=reply)

        action = parse_action(reply)
        if action is None:
            self.events.emit("no_action", agent=agent.id)
            return

        name, args = action["tool"], action["args"]
        self.events.emit("tool_call", agent=agent.id, tool=name, args=args)
        try:
            agent.tools.call(name, **args)
        except Exception as exc:
            self.events.emit("tool_error", agent=agent.id, tool=name,
                             error=str(exc))

    # -- run loop ---------------------------------------------------------

    def run(self) -> str:
        """Run until an agent finishes, budget exhausted, or timeout."""
        self.events.emit("run_start", task=self.task,
                         agents=[a.id for a in self.agents])
        deadline = time.time() + self.timeout_s
        cursor = 0
        for step in range(self.max_steps):
            if self._finish_event.is_set():
                break
            if time.time() > deadline:
                self.events.emit("timeout", step=step)
                break
            agent = self.agents[cursor % len(self.agents)]
            cursor += 1
            client = getattr(agent, "client", None)
            if client is None:
                self.events.emit("no_client", agent=agent.id)
                continue
            self._step(agent, client)

        if self._finish_event.is_set():
            self.events.emit("run_end", reason="finish",
                             finished_by=self.finished_by)
            return self.result or ""
        self.events.emit("run_end", reason="budget_exhausted")
        return ""