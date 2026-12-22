"""Agent: an identity WITHOUT a role.

Law 1: no roles are hardcoded anywhere. An Agent is constructed with
``role=None`` and nothing in this codebase ever assigns a role, title,
or function. The ONLY way a role can exist is if the human user
explicitly passes ``role_prompt`` at runtime (Law 2).
"""

from __future__ import annotations

import threading
from typing import Optional


class Agent:
    """A single swarm participant.

    Attributes
    ----------
    id:
        Identity string. NOT a role.
    role:
        Always ``None`` unless the user explicitly supplied ``role_prompt``
        at runtime. Never set by the harness itself.
    memory:
        The agent's private, persistent memory (never shared).
    inbox:
        List of message dicts ``{"from", "text", "ts"}``. The only channel
        through which coordination happens (besides the shared board).
    tools:
        Tool registry the agent may use freely. The harness does not force
        any particular tool or order of use.
    """

    def __init__(self, agent_id: str, memory=None, tools=None,
                 role_prompt: Optional[str] = None):
        self.id = agent_id
        # Law 1/2: role is None by default. The only exception is an
        # explicit user-provided role_prompt, injected verbatim into the
        # prompt at runtime. It is NOT a persistent identity.
        self.role: Optional[str] = role_prompt
        self.role_prompt: Optional[str] = role_prompt
        self.memory = memory
        self.tools = tools
        self.inbox: list[dict] = []
        self._lock = threading.Lock()

    # -- messaging -----------------------------------------------------

    def receive(self, sender: str, text: str) -> None:
        """Deliver a message into this agent's inbox (thread-safe)."""
        import time
        with self._lock:
            self.inbox.append({"from": sender, "text": text, "ts": time.time()})

    def unread(self) -> list[dict]:
        with self._lock:
            return list(self.inbox)

    def drain(self) -> list[dict]:
        """Return and clear the inbox."""
        with self._lock:
            msgs = list(self.inbox)
            self.inbox.clear()
            return msgs

    # -- prompt --------------------------------------------------------

    def system_prompt(self) -> str:
        """Build the system prompt.

        The agent is free: it chooses its own actions, tools, collaborators
        and moment to finish. A role appears ONLY if the user explicitly
        provided ``role_prompt``.
        """
        base = (
            f"You are agent '{self.id}' in a swarm working on ONE shared task. "
            "You have no assigned role, title or function. "
            "You are completely free: you choose your own actions, tools, "
            "collaborators and the moment to finish. "
            "Coordination happens only through messages (send_message / "
            "read_messages) and the shared board (board_post / board_read). "
            "There is no leader and no fixed order. "
            "You own a private persistent memory (remember / recall) that is "
            "never shared with other agents. "
            "The run ends as soon as ANY agent calls finish(answer)."
        )
        if self.role_prompt:
            base += (
                "\n\nThe human user explicitly gave you this role for this "
                f"run only: {self.role_prompt!r}"
            )
        return base

    def __repr__(self) -> str:  # pragma: no cover
        return f"Agent(id={self.id!r}, role={self.role!r})"