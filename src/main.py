"""Entrypoint: ``python3 -m src.main``.

Loads config.json, builds agents (role=None by default), wires LLM clients
and runs the swarm on the shared task given on the command line.

Usage:
    python3 -m src.main "your shared task" [--config config.json]
                           [--agents 4] [--role-prompt "optional user role"]
                           [--dry-run]

``--dry-run`` uses a built-in fake LLM (no network) so the harness can be
exercised without an endpoint.
"""

from __future__ import annotations

import argparse
import sys
from typing import List

from .agent import Agent
from .board import Board
from .memory import PrivateMemory
from .swarm import Swarm


class FakeClient:
    """Deterministic offline client for demos/tests (no network)."""

    def __init__(self, agent_id: str) -> None:
        self.agent_id = agent_id
        self._turn = 0

    def chat(self, messages, **overrides) -> str:
        self._turn += 1
        # First turn: post to the board. Second: finish.
        if self._turn == 1:
            return '{"tool": "board_post", "args": {"text": ' + \
                   f'"hello from {self.agent_id}"' + "}}"
        return '{"tool": "finish", "args": {"answer": ' + \
               f'"fake answer from {self.agent_id}"' + "}}"


def build_agents(n: int, role_prompt: str | None = None,
                 memory_dir: str = "memory") -> List[Agent]:
    """Create n agents. Law 1: role is None unless the user gave one."""
    agents = []
    for i in range(n):
        agent = Agent(agent_id=f"agent_{i}",
                      memory=PrivateMemory(f"agent_{i}", base_dir=memory_dir),
                      role_prompt=role_prompt)
        agents.append(agent)
    return agents


def main(argv: List[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Role-free LLM swarm harness")
    parser.add_argument("task", help="the ONE shared task")
    parser.add_argument("--config", default="config.json")
    parser.add_argument("--agents", type=int, default=None,
                        help="override number of agents from config")
    parser.add_argument("--role-prompt", default=None,
                        help="optional role given explicitly by the user")
    parser.add_argument("--dry-run", action="store_true",
                        help="use a fake offline LLM (no network)")
    args = parser.parse_args(argv)

    n = args.agents
    max_steps = 40
    timeout_s = 600

    if args.dry_run:
        n = n or 4
        llm_factory = lambda agent: FakeClient(agent.id)  # noqa: E731
    else:
        from .llm import load_config, build_clients
        config = load_config(args.config)
        n = n or int(config.get("agents", 4))
        max_steps = int(config.get("max_steps", 40))
        timeout_s = int(config.get("timeout_s", 600))
        clients = build_clients(config, n)
        llm_factory = lambda agent: clients[  # noqa: E731
            int(agent.id.split("_")[-1]) % len(clients)]

    agents = build_agents(n, role_prompt=args.role_prompt)
    for agent, client in zip(agents,
                             [llm_factory(a) for a in agents]):
        agent.client = client

    board = Board("board.jsonl")
    swarm = Swarm(task=args.task, agents=agents, board=board,
                  llm_factory=llm_factory, max_steps=max_steps,
                  timeout_s=timeout_s, repo_root=".")
    result = swarm.run()
    print("RESULT:", result if result else "(no finish() called)")
    return 0 if result else 1


if __name__ == "__main__":
    sys.exit(main())